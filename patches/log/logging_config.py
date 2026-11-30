# Stub for the missing dev/log/logging_config.py (dev/log/ is in the upstream .gitignore).
# Writes INFO logs to dev/Output/jasper.log (override with JASPER_LOG env var).
import logging, os
def setup_logging(level=logging.INFO):
    path = os.environ.get("JASPER_LOG", os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "Output", "jasper.log"))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    root = logging.getLogger()
    if not root.handlers:
        logging.basicConfig(filename=path, level=level, format="%(asctime)s %(levelname)s %(message)s")
