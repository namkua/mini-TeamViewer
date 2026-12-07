import io
import threading
import time
import logging
from PIL import Image, ImageDraw

logger = logging.getLogger("agent.capture")


class ScreenCapturer:
    """Lớp chịu trách nhiệm chụp khung hình desktop cho cả luồng WebRTC (RGB) và WebSocket (JPEG)"""

    def __init__(self, max_width: int = 1920, max_height: int = 1080, quality: int = 75):
        self.max_width = max_width
        self.max_height = max_height
        self.quality = quality
        self.sct = None
        self.monitor = None
        self.is_mock = False
        self.real_width = 1920
        self.real_height = 1080
        # Mỗi thread giữ một instance mss riêng (bắt buộc trên Windows/macOS khi chụp song song)
        self._thread_local = threading.local()
        self._jpeg_lock = threading.Lock()
        # Tái sử dụng buffer thay vì tạo mới mỗi frame → giảm GC overhead
        self._buffer = io.BytesIO()
        self.last_raw = None
        self.last_jpeg = None
        self._init_capturer()

    def _init_capturer(self):
        try:
            import mss
            sct = mss.mss()
            self.sct = sct
            self._thread_local.sct = sct
            # Lấy màn hình chính (monitors[1])
            self.monitor = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
            self.real_width = self.monitor["width"]
            self.real_height = self.monitor["height"]
            logger.info(f"Screen capturer initialized. Resolution: {self.real_width}x{self.real_height}")
        except Exception as e:
            logger.warning(f"Could not initialize native screen capturer ({e}). Falling back to mock screen mode.")
            self.is_mock = True
            self.real_width = 1280
            self.real_height = 720

    def _get_sct(self):
        """Lấy instance mss an toàn theo từng thread"""
        if self.is_mock:
            return None
        sct = getattr(self._thread_local, "sct", None)
        if sct is None:
            import mss
            sct = mss.mss()
            self._thread_local.sct = sct
        return sct

    def capture_rgb_image(self) -> Image.Image:
        """Chụp màn hình và trả về PIL Image RGB có kích thước chẵn (tối ưu cho bộ mã hóa VP8/H.264)"""
        if self.is_mock:
            return self._build_mock_image()

        try:
            sct = self._get_sct()
            if sct is None or self.monitor is None:
                return self._build_mock_image()

            sct_img = sct.grab(self.monitor)
            img = Image.frombytes("RGB", sct_img.size, sct_img.bgra, "raw", "BGRX")

            if img.width > self.max_width or img.height > self.max_height:
                img.thumbnail((self.max_width, self.max_height), Image.Resampling.BILINEAR)

            # Video encoder YUV420p yêu cầu chiều rộng & chiều cao là số chẵn
            even_w = max(2, img.width & ~1)
            even_h = max(2, img.height & ~1)
            if img.width != even_w or img.height != even_h:
                img = img.resize((even_w, even_h), Image.Resampling.BILINEAR)

            return img
        except Exception as e:
            logger.error(f"Error capturing RGB screen: {e}. Switching to mock.")
            self.is_mock = True
            return self._build_mock_image()

    def capture_jpeg_if_changed(self, force: bool = False) -> tuple[bytes, bool]:
        """Chụp màn hình và trả về (jpeg_bytes, changed).
        Khi màn hình đứng yên (raw bytes không đổi) và force=False, trả về (last_jpeg, False)
        để Agent bỏ qua gửi mạng nhằm tránh nghẽn TCP và giữ Ping thấp."""
        if self.is_mock:
            return self._generate_mock_frame(), True

        try:
            sct = self._get_sct()
            if sct is None or self.monitor is None:
                return self._generate_mock_frame(), True

            # 1. Chụp màn hình bằng mss (siêu nhanh)
            sct_img = sct.grab(self.monitor)

            with self._jpeg_lock:
                # Kiểm tra nếu màn hình đứng yên (không thay đổi pixel)
                if not force and self.last_raw == sct_img.raw and self.last_jpeg is not None:
                    return self.last_jpeg, False

                quality = self.quality
                max_w = self.max_width
                max_h = self.max_height

            img = Image.frombytes("RGB", sct_img.size, sct_img.bgra, "raw", "BGRX")

            # 2. Resize nếu vượt quá kích thước cho phép để tối ưu băng thông (giữ đúng tỉ lệ gốc)
            if img.width > max_w or img.height > max_h:
                img.thumbnail((max_w, max_h), Image.Resampling.BILINEAR)

            # 3. Nén JPEG: dùng chuẩn 4:2:0 mặc định giúp giảm 80% dung lượng frame
            with self._jpeg_lock:
                self._buffer.seek(0)
                self._buffer.truncate()
                img.save(self._buffer, format="JPEG", quality=quality, optimize=False)
                self.last_raw = sct_img.raw
                self.last_jpeg = self._buffer.getvalue()
                return self.last_jpeg, True

        except Exception as e:
            logger.error(f"Error capturing real screen: {e}. Switching to mock.")
            self.is_mock = True
            return self._generate_mock_frame(), True

    def capture_jpeg_bytes(self) -> bytes:
        """Chụp màn hình và trả về chuỗi byte nhị phân định dạng JPEG (cho WebSocket Fallback)"""
        jpeg_bytes, _ = self.capture_jpeg_if_changed(force=False)
        return jpeg_bytes

    def _build_mock_image(self) -> Image.Image:
        """Tạo khung hình PIL RGB mô phỏng khi test trên máy không có GUI"""
        w = max(2, self.max_width & ~1)
        h = max(2, self.max_height & ~1)
        img = Image.new("RGB", (w, h), color=(24, 24, 27))
        draw = ImageDraw.Draw(img)

        # Vẽ lưới grid
        for x in range(0, w, 80):
            draw.line([(x, 0), (x, h)], fill=(39, 39, 42), width=1)
        for y in range(0, h, 80):
            draw.line([(0, y), (w, y)], fill=(39, 39, 42), width=1)

        # Vẽ hộp thông tin ở giữa
        cur_time = time.strftime("%H:%M:%S")
        text = f"MOCK DESKTOP STREAM [PTIT LTM]\nTime: {cur_time}\nResolution: {self.real_width}x{self.real_height}"
        draw.text((100, 100), text, fill=(59, 130, 246))
        return img

    def _generate_mock_frame(self) -> bytes:
        """Nén khung hình mô phỏng thành JPEG"""
        img = self._build_mock_image()
        buffer = io.BytesIO()
        img.save(buffer, format="JPEG", quality=self.quality)
        return buffer.getvalue()

    def update_quality_config(self, quality: int | None = None, scale: float | None = None):
        """Cập nhật độ phân giải hoặc chất lượng nén theo yêu cầu động từ Web"""
        with self._jpeg_lock:
            if quality is not None:
                self.quality = max(10, min(quality, 95))
                logger.info(f"Updated JPEG quality to {self.quality}")
            if scale is not None:
                self.max_width = int(self.real_width * scale)
                self.max_height = int(self.real_height * scale)
                logger.info(f"Updated stream max resolution to {self.max_width}x{self.max_height}")
            # Reset buffer khi thay đổi cấu hình
            self._buffer = io.BytesIO()
            self.last_raw = None
            self.last_jpeg = None
