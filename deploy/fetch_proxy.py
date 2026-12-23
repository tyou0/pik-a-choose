"""Fetch the reviewed public source and stage the integration for a remote build."""
import io
import shutil
import tarfile
import urllib.request
from pathlib import Path

COMMIT = "90c447d3a8727d115aa7552ec93ce023736ed492"
root = Path(__file__).resolve().parents[1]
source = root / ".build/CLIProxyAPI"
if not source.exists():
    request = urllib.request.Request("https://api.github.com/repos/router-for-me/CLIProxyAPI/tarball/" + COMMIT,
                                     headers={"User-Agent": "pik-a-choose-build"})
    with urllib.request.urlopen(request, timeout=60) as response:
        archive = response.read()
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as tar:
        for member in tar.getmembers():
            parts = Path(member.name).parts
            if len(parts) < 2:
                continue
            member.name = str(Path(*parts[1:]))
            tar.extract(member, source, filter="data")
shutil.copytree(root / "plugin", source / "pik-plugin", dirs_exist_ok=True)
print("Pinned CLIProxyAPI source and plugin staged; run deploy/prepare_host.py next")
