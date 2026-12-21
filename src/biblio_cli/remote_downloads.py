"""Short-lived, single-instance download jobs for a private HTTP deployment."""

import asyncio
from dataclasses import dataclass
from hashlib import file_digest
import os
from pathlib import Path
from secrets import token_urlsafe
import shutil
import signal
import sys
from tempfile import TemporaryDirectory

from .downloads import anonymous_environment


FILE_LIMIT = 32 * 1024 * 1024
RESOURCE_LIMIT = 8 * 1024 * 1024
JOB_TIMEOUT = 600
RETENTION = 900
MAX_JOBS = 8


@dataclass
class Job:
    status: str = "pending"
    path: Path | None = None
    md5: str = ""
    sha256: str = ""
    error: str = ""


class RemoteDownloads:
    def __init__(self, base_url: str):
        self.base_url = base_url.rstrip("/")
        self.storage = TemporaryDirectory(prefix="biblio-remote-")
        self.jobs: dict[str, Job] = {}
        self.active: asyncio.Task | None = None

    def submit(self, md5: str, isbn: str | None, extension: str | None) -> str:
        if self.active is not None and not self.active.done():
            raise RuntimeError("Another download is running. Try again shortly.")
        if len(self.jobs) >= MAX_JOBS:
            raise RuntimeError("Temporary storage is full. Try again after older downloads expire.")
        key = token_urlsafe(24)
        self.jobs[key] = Job()
        self.active = asyncio.create_task(self._run(key, md5, isbn, extension))
        return key

    async def _run(self, key: str, md5: str, isbn: str | None, extension: str | None):
        job = self.jobs[key]
        folder = Path(self.storage.name) / key
        try:
            folder.mkdir()
            job.path = await fetch_file(folder, md5, isbn, extension)
            with job.path.open("rb") as file:
                job.md5 = file_digest(file, "md5").hexdigest()
            with job.path.open("rb") as file:
                job.sha256 = file_digest(file, "sha256").hexdigest()
            job.status = "ready"
        except (OSError, RuntimeError) as error:
            job.status = "failed"
            job.error = str(error)
            shutil.rmtree(folder, ignore_errors=True)
        finally:
            asyncio.get_running_loop().call_later(RETENTION, self._expire, key)

    def _expire(self, key: str):
        self.jobs.pop(key, None)
        shutil.rmtree(Path(self.storage.name) / key, ignore_errors=True)

    def details(self, key: str) -> dict[str, str]:
        job = self.jobs[key]
        data = {"job_id": key, "status": job.status}
        if job.status == "ready" and job.path is not None:
            data.update(name=job.path.name, md5=job.md5, sha256=job.sha256, format=job.path.suffix.lstrip("."), url=f"{self.base_url}/files/{key}")
            if job.path.stat().st_size <= RESOURCE_LIMIT:
                data["resource_uri"] = f"biblio://download/{key}"
        if job.error:
            data["error"] = job.error
        return data

    def ready_file(self, key: str) -> Path:
        job = self.jobs[key]
        if job.status != "ready" or job.path is None:
            raise KeyError(key)
        return job.path

    async def close(self):
        if self.active is not None and not self.active.done():
            self.active.cancel()
            try:
                await self.active
            except asyncio.CancelledError:
                pass
        self.storage.cleanup()


async def fetch_file(directory: Path, md5: str, isbn: str | None, extension: str | None) -> Path:
    args = ["get", md5, "-o", str(directory)]
    if isbn:
        args.extend(["--isbn", isbn])
    if extension:
        args.extend(["--ext", extension])
    env = anonymous_environment()
    env["FOLIO_OPEN"] = "0"
    process = await asyncio.create_subprocess_exec(
        sys.executable, "-m", __name__, *args, env=env,
        stdout=asyncio.subprocess.PIPE, start_new_session=True,
    )
    try:
        stdout, _ = await asyncio.wait_for(process.communicate(), JOB_TIMEOUT)
    except TimeoutError as error:
        raise RuntimeError("The source did not finish in time.") from error
    finally:
        if process.returncode is None:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            await process.wait()
    if process.returncode:
        raise RuntimeError("No eligible source delivered a complete file within the download limits.")
    path = Path(os.fsdecode(stdout).rstrip("\r\n")).resolve()
    if path.parent != directory.resolve() or not path.is_file() or path.stat().st_size > FILE_LIMIT:
        raise RuntimeError("No verified file is available within the download limits.")
    return path


if __name__ == "__main__":
    import resource

    from .cli import entrypoint

    resource.setrlimit(resource.RLIMIT_FSIZE, (FILE_LIMIT, FILE_LIMIT))
    raise SystemExit(entrypoint())
