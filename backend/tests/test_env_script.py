import json
import subprocess
import sys
from pathlib import Path


def test_env_initializer_creates_secret_without_overwriting_existing_file(tmp_path):
    root = Path(__file__).resolve().parents[2]
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    script = scripts / "init_local_env.py"
    script.write_bytes((root / "scripts/init_local_env.py").read_bytes())
    (tmp_path / ".env.example").write_bytes((root / ".env.example").read_bytes())
    first = subprocess.run([sys.executable, str(script)], capture_output=True)
    assert first.returncode == 0
    contents = (tmp_path / ".env").read_bytes()
    token_line = next(line for line in contents.decode().splitlines()
                      if line.startswith("AGENT_API_TOKENS="))
    token = json.loads(token_line.split("=", 1)[1].strip("'"))["demo"]
    assert len(token) >= 24 and token.encode() not in first.stdout
    assert f"AGENT_WEB_TOKEN={token}\n" in contents.decode()
    second = subprocess.run([sys.executable, str(script)], capture_output=True)
    assert second.returncode != 0
    assert (tmp_path / ".env").read_bytes() == contents
