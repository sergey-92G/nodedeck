import logging
import os

import uvicorn
from dotenv import load_dotenv

load_dotenv('/config/netdash.env', override=False)

from app.config import resolve_listen_port

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
logger = logging.getLogger("netdash")

if __name__ == "__main__":
    port = resolve_listen_port()
    logger.info("NodeDeck listening on port %s", port)
    uvicorn.run("app.main:app", host=os.environ.get("NETDASH_LISTEN_HOST", "0.0.0.0"), port=port, reload=False)
