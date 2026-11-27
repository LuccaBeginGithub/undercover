"""Run the context service on loopback."""

import uvicorn
from dotenv import load_dotenv

if __name__ == "__main__":
    load_dotenv()
    uvicorn.run("context.server:app", host="127.0.0.1", port=8006)
