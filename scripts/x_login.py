"""Connect your branch's X account to its posting robot. Run once on your own computer.

    python x_login.py          (on Windows, if that doesn't work: py x_login.py)

It asks for your X app's Client ID and Client Secret, opens X in your browser so you can say
"Authorize app" (signed in as the BRANCH's X account), then shows a long code. Save that code in your
robot's GitHub repo as the secret X_REFRESH_TOKEN. Guide: https://daemeous.github.io/rb-kits/x.html

The code is a password for posting as your branch. Don't send it to anyone (including us), and don't
paste it anywhere except that GitHub secret. Nothing is sent anywhere except to X itself.
Needs only Python 3: nothing to install.
"""
import base64, getpass, hashlib, http.server, json, secrets, subprocess, sys, threading, urllib.error
import urllib.parse, urllib.request, webbrowser

PORT = 8765
CALLBACK = f"http://127.0.0.1:{PORT}/callback"
SCOPES = "tweet.read tweet.write users.read media offline.access"
GUIDE = "https://daemeous.github.io/rb-kits/x.html"


def main():
    print(__doc__.split("\n\n")[2].replace("\n", " ").strip(), "\n")
    print(f"First, in your X app's settings, the Callback URI must be exactly:  {CALLBACK}\n")
    cid = input("Client ID: ").strip()
    csec = getpass.getpass("Client Secret (it won't show as you type or paste; press Enter after): ").strip()
    if not cid or not csec:
        sys.exit("Both are needed. They're under your app's 'Keys and tokens', OAuth 2.0 Client ID and Client Secret.")
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    state = secrets.token_urlsafe(16)
    url = "https://x.com/i/oauth2/authorize?" + urllib.parse.urlencode({
        "response_type": "code", "client_id": cid, "redirect_uri": CALLBACK, "scope": SCOPES,
        "state": state, "code_challenge": challenge, "code_challenge_method": "S256"})
    result = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            if not self.path.startswith("/callback"):
                self.send_response(404); self.end_headers(); return
            if q.get("state", [""])[0] != state:
                result["error"] = "The reply didn't match this window. Close the browser tab and run x_login.py again."
            elif "error" in q:
                result["error"] = f"X said: {q['error'][0]}. If you clicked Cancel, run x_login.py again."
            else:
                result.update(exchange(cid, csec, q.get("code", [""])[0], verifier))   # the code dies in 30 seconds
            msg = result.get("error") or "Done. Go back to the black window to get your code. You can close this tab."
            self.send_response(200); self.send_header("Content-Type", "text/html; charset=utf-8"); self.end_headers()
            self.wfile.write(f"<p style='font:18px sans-serif;margin:3em'>{msg}</p>".encode())
            threading.Thread(target=self.server.shutdown, daemon=True).start()

    try:
        server = http.server.HTTPServer(("127.0.0.1", PORT), Handler)
    except OSError:
        sys.exit(f"Something else is using port {PORT}. Close other copies of this window and try again.")
    print("\nOpening X in your browser. Check it's signed in as the BRANCH's X account, then click 'Authorize app'.")
    print(f"If no browser opens, copy this into one:\n{url}\n")
    webbrowser.open(url)
    server.serve_forever()
    if "error" in result:
        sys.exit(result["error"])
    rt = result["refresh_token"]
    print(f"\nConnected to X as @{result.get('username', '?')}. If that's not the branch's account, sign out of X, "
          "sign in as the branch and run this again.")
    copied = False
    if sys.platform == "win32":
        try:
            subprocess.run("clip", input=rt.encode("utf-16-le"), check=True); copied = True
        except Exception:
            pass
    print("\nYour code (already copied, just paste it)" if copied else "\nYour code:")
    print(f"\n{rt}\n")
    print("In your robot's GitHub repo: Settings > Secrets and variables > Actions > New repository secret.\n"
          "Name: X_REFRESH_TOKEN   Secret: paste the code. Then carry on with the guide:", GUIDE)
    print("\nDon't send this code to anyone. It works once: the robot swaps it for a new one each time it posts.")


def exchange(cid, csec, code, verifier):
    basic = base64.b64encode(f"{urllib.parse.quote(cid, safe='')}:{urllib.parse.quote(csec, safe='')}".encode()).decode()
    body = urllib.parse.urlencode({"grant_type": "authorization_code", "code": code, "redirect_uri": CALLBACK,
                                   "code_verifier": verifier, "client_id": cid}).encode()
    req = urllib.request.Request("https://api.x.com/2/oauth2/token", data=body, method="POST", headers={
        "Authorization": f"Basic {basic}", "Content-Type": "application/x-www-form-urlencoded"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            tok = json.load(r)
    except urllib.error.HTTPError as e:
        why = e.read().decode("utf-8", "replace")[:300]
        return {"error": f"X wouldn't finish the login ({e.code}: {why}). Check the Client ID and Secret, that the "
                         f"app type is 'Web App, Automated App or Bot', and the Callback URI is {CALLBACK}. See {GUIDE}"}
    if "refresh_token" not in tok:
        return {"error": "X didn't give a long-lasting login. Run this again (it asks for offline access)."}
    out = {"refresh_token": tok["refresh_token"]}
    try:
        me = urllib.request.Request("https://api.x.com/2/users/me", headers={"Authorization": f"Bearer {tok['access_token']}"})
        with urllib.request.urlopen(me, timeout=30) as r:
            out["username"] = json.load(r)["data"]["username"]
    except Exception:
        pass
    return out


if __name__ == "__main__":
    main()
