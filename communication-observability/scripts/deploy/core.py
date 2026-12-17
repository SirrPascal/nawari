"""Update only an existing nawari-core through the installed Compose project."""

import json
import re
import subprocess
import time
from scripts.deploy.dubai import require


def invoke(action: str, digest: str = "") -> dict:
    args = ["/usr/bin/sudo", "-n", "/usr/local/bin/nawari-core-image", action]
    if digest:
        require(bool(re.fullmatch(r"sha256:[0-9a-f]{64}", digest)), "image digest")
        args.append(digest)
    return json.loads(subprocess.check_output(args, timeout=360))


class Core:
    def backup(self) -> dict:
        invoke("health")
        current = invoke("status")
        require(current["health"] == "healthy", "unhealthy baseline")
        return current

    def apply(self, artifact, checkpoint, before):
        checkpoint(artifact)
        invoke("set", artifact["digest"])
        return artifact

    def verify(self, artifact, owned):
        require(artifact == owned, "image mismatch")
        for _ in range(30):
            state = invoke("status")
            if (
                state["health"] == "healthy"
                and state["digest"] == artifact["digest"]
                and state["revision"] == artifact["revision"]
            ):
                invoke("health")
                return
            time.sleep(4)
        raise ValueError("image revision or health mismatch")

    def restore(self, before, owned):
        if owned:
            invoke("set", before["digest"])
        self.verify(before, before)
