"""Process-wide locks for native libraries that are not thread-safe."""
import threading

# Tesseract / Leptonica (used through PyMuPDF) crashes with "Attempt to use Leptonica from 2 threads at once".
TESSERACT_LOCK = threading.RLock()
