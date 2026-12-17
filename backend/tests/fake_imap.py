"""极简 IMAP 服务器（只够 imaplib 读邮件用，不加密、不验证登录），用来测试邮件远程命令。

from fake_imap import FakeImap
srv = FakeImap(); srv.add("SET T", "5", "boss@example.invalid"); print(srv.port); ...; srv.close()
"""
import re
import socket
import threading
from email.message import EmailMessage


class FakeImap:
    def __init__(self):
        self.msgs = []          # [(uid, bytes)]
        self.uid = 0
        self.lock = threading.Lock()
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(5)
        self.port = self.sock.getsockname()[1]
        threading.Thread(target=self._accept, daemon=True).start()

    def add(self, subject, body, sender="someone@example.com"):
        m = EmailMessage()
        m["Subject"], m["From"], m["To"] = subject, sender, "lab@example.com"
        m.set_content(body)
        with self.lock:
            self.uid += 1
            self.msgs.append((self.uid, m.as_bytes()))

    def close(self):
        self.sock.close()

    def _accept(self):
        while True:
            try:
                c, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(c,), daemon=True).start()

    def _serve(self, c):
        f = c.makefile("rb")
        out = lambda s: c.sendall(s if isinstance(s, bytes) else s.encode())  # noqa: E731
        out("* OK fake IMAP ready\r\n")
        try:
            for line in f:
                line = line.decode().rstrip("\r\n")
                tag, cmd, *rest = line.split(" ", 2) + [""]
                arg = rest[0]
                cmd = cmd.upper()
                with self.lock:
                    msgs = list(self.msgs)
                    nxt = self.uid + 1
                if cmd == "UID":
                    sub, _, a2 = arg.partition(" ")
                    cmd, arg = "UID " + sub.upper(), a2
                if cmd == "CAPABILITY":
                    out(f"* CAPABILITY IMAP4rev1\r\n{tag} OK done\r\n")
                elif cmd in ("LOGIN", "NOOP"):
                    out(f"{tag} OK done\r\n")
                elif cmd in ("SELECT", "EXAMINE"):
                    out(f"* {len(msgs)} EXISTS\r\n* 0 RECENT\r\n* OK [UIDVALIDITY 1]\r\n* OK [UIDNEXT {nxt}]\r\n{tag} OK [READ-ONLY] done\r\n")
                elif cmd == "STATUS":
                    out(f'* STATUS "INBOX" (UIDNEXT {nxt} MESSAGES {len(msgs)})\r\n{tag} OK done\r\n')
                elif cmd == "UID SEARCH":
                    n = int(re.search(r"UID (\d+):\*", arg).group(1))
                    uids = [u for u, _ in msgs if u >= n] or ([msgs[-1][0]] if msgs else [])
                    out(f"* SEARCH {' '.join(map(str, uids))}\r\n{tag} OK done\r\n")
                elif cmd == "UID FETCH":
                    u = int(arg.split()[0])
                    for seq, (uu, raw) in enumerate(msgs, 1):
                        if uu == u:
                            out(f"* {seq} FETCH (UID {u} BODY[] {{{len(raw)}}}\r\n".encode() + raw + b")\r\n")
                    out(f"{tag} OK done\r\n")
                elif cmd == "LOGOUT":
                    out(f"* BYE\r\n{tag} OK done\r\n")
                    break
                else:
                    out(f"{tag} BAD unknown\r\n")
        except OSError:
            pass
        finally:
            c.close()
