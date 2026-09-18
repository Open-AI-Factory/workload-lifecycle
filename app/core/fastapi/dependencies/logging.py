import logging

from fastapi import BackgroundTasks
from uvicorn.logging import ColourizedFormatter

logger = logging.getLogger("exception_logger")
logger.setLevel(logging.DEBUG)

_handler = logging.StreamHandler()
_handler.setFormatter(ColourizedFormatter("%(levelprefix)s %(message)s"))
logger.addHandler(_handler)


class Logging:
    def __init__(self, background_task: BackgroundTasks):
        background_task.add_task(self._send_log)

    async def _send_log(self):
        pass
