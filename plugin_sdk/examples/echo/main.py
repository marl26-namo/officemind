import json
import sys


request = json.loads(sys.stdin.readline())
response = {
    "ok": True,
    "action": request["action"],
    "payload": request.get("payload", {}),
}
sys.stdout.write(json.dumps(response) + "\n")
