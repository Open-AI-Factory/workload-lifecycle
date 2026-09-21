import logging
import logging.handlers

from fastapi import BackgroundTasks
from uvicorn.logging import ColourizedFormatter

logger = logging.getLogger("exception_logger")
logger.setLevel(logging.DEBUG)

_stream_handler = logging.StreamHandler()
_stream_handler.setFormatter(ColourizedFormatter("%(levelprefix)s %(message)s"))
logger.addHandler(_stream_handler)

# _file_handler = logging.handlers.TimedRotatingFileHandler(
#     "app.log", when="midnight", interval=1, backupCount=7
# )
# _file_handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
# logger.addHandler(_file_handler)


class Logging:
    def __init__(self, background_task: BackgroundTasks):
        background_task.add_task(self._send_log)

    async def _send_log(self):
        pass
