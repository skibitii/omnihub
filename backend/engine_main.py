"""Entry point of the bundled engine."""
import asyncio
import multiprocessing

from omnihub.__main__ import main

if __name__ == "__main__":
    multiprocessing.freeze_support()
    asyncio.run(main())
