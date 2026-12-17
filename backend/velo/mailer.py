# SPDX-License-Identifier: GPL-3.0-only
"""邮件发送（SMTP）、接收（IMAP，用于邮件远程命令）与本机保存的邮箱密码。

密码 / 授权码用 Windows DPAPI 加密后存在 %LOCALAPPDATA%\\InstrUser_VeloSpectra\\smtp_pass.bin（接收另设时 imap_pass.bin），
只有这台电脑上的同一个 Windows 账号能解开；不写入配置 JSON。
"""
from __future__ import annotations

import email
import email.header
import email.utils
import imaplib
import logging
import os
import re
import smtplib
import ssl
import threading
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid

from .product import user_data_dir

log = logging.getLogger("velo.mail")

_DIR = user_data_dir()
_PASS = os.path.join(_DIR, "smtp_pass.bin")
_FILES = {"smtp": _PASS, "imap": os.path.join(_DIR, "imap_pass.bin")}


class MailError(Exception):
    pass


# ------------------------------------------------------------ 密码（DPAPI）

def save_password(pw: str, which: str = "smtp") -> None:
    import win32crypt
    os.makedirs(_DIR, exist_ok=True)
    blob = win32crypt.CryptProtectData(pw.encode("utf-8"), "InstrUser_VeloSpectra " + which.upper(), None, None, None, 0)
    with open(_FILES[which], "wb") as f:
        f.write(blob)


def clear_password(which: str = "smtp") -> None:
    if os.path.exists(_FILES[which]):
        os.remove(_FILES[which])


def has_password(which: str = "smtp") -> bool:
    return os.path.exists(_FILES[which])


def load_password(which: str = "smtp") -> str:
    if not os.path.exists(_FILES[which]):
        return ""
    import win32crypt
    try:
        with open(_FILES[which], "rb") as f:
            return win32crypt.CryptUnprotectData(f.read(), None, None, None, 0)[1].decode("utf-8")
    except Exception as e:   # 换了电脑或 Windows 账号
        raise MailError(f"本机保存的邮箱密码无法解密（可能换了电脑或 Windows 账号），请在全局设置里重新输入：{e}")


# ------------------------------------------------------------ 发送

def recipients(s: str) -> list[str]:
    return [x.strip() for x in str(s or "").replace("，", ";").replace(",", ";").replace("；", ";").split(";") if x.strip()]


def send(settings: dict, to: list[str], subject: str, body: str, attachments: list[tuple[str, bytes]] = (),
         timeout: float = 30) -> None:
    """发一封邮件。attachments: [(文件名, PNG 字节)]。失败抛 MailError（说明原因）。"""
    host = (settings.get("smtp_host") or "").strip()
    if not host:
        raise MailError("全局设置里没有填邮件服务器地址")
    if not to:
        raise MailError("没有收件人")
    user = (settings.get("smtp_user") or "").strip()
    enc = settings.get("smtp_enc") or "SSL"
    try:
        port = int(settings.get("smtp_port") or (465 if enc == "SSL" else 587 if enc == "STARTTLS" else 25))
    except ValueError:
        raise MailError(f"端口「{settings.get('smtp_port')}」不是数字")
    pw = load_password()

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = formataddr((settings.get("smtp_from") or "InstrUser_VeloSpectra", user or "instruser_velospectra@localhost"))
    msg["To"] = ", ".join(to)
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid()
    msg.set_content(body)
    for name, data in attachments:
        msg.add_attachment(data, maintype="image", subtype="png", filename=name)

    try:
        ctx = ssl.create_default_context()
        if enc == "SSL":
            srv = smtplib.SMTP_SSL(host, port, timeout=timeout, context=ctx)
        else:
            srv = smtplib.SMTP(host, port, timeout=timeout)
        with srv:
            if enc == "STARTTLS":
                srv.starttls(context=ctx)
            if user and pw:
                srv.login(user, pw)
            srv.send_message(msg)
    except smtplib.SMTPAuthenticationError as e:
        raise MailError(f"登录被拒绝（账号或密码/授权码不对；QQ、163 等邮箱要用“授权码”而不是登录密码）：{_why(e)}")
    except smtplib.SMTPRecipientsRefused as e:
        raise MailError(f"收件人被拒绝：{', '.join(e.recipients)}")
    except smtplib.SMTPException as e:
        raise MailError(f"邮件服务器报错：{_why(e)}")
    except ssl.SSLError as e:
        raise MailError(f"加密连接失败（加密方式和端口是否对应？SSL 一般是 465，STARTTLS 一般是 587）：{e}")
    except (OSError, TimeoutError) as e:
        raise MailError(f"连不上邮件服务器 {host}:{port}（检查地址、端口和这台电脑能否上外网）：{e}")


def _why(e) -> str:
    if getattr(e, "smtp_error", None):
        err = e.smtp_error
        return err.decode("utf-8", "replace") if isinstance(err, bytes) else str(err)
    return str(e)


def send_async(settings: dict, to, subject, body, attachments, done) -> None:
    """后台发送；结束后调用 done(错误说明或 None)。"""
    def run():
        try:
            send(settings, to, subject, body, attachments)
            done(None)
        except MailError as e:
            done(str(e))
        except Exception as e:   # noqa: BLE001
            log.exception("发送邮件出错")
            done(f"发送出错：{e!r}")
    threading.Thread(target=run, daemon=True, name="mail").start()


# ------------------------------------------------------------ 接收（IMAP）：邮件远程命令

def _dec(h) -> str:
    """解码邮件头（=?utf-8?b?...?= 之类）。"""
    out = []
    for part, cs in email.header.decode_header(h or ""):
        out.append(part.decode(cs or "utf-8", "replace") if isinstance(part, bytes) else part)
    return "".join(out)


def _body_text(msg) -> str:
    """取邮件正文的纯文本（没有纯文本时把 HTML 去掉标签）。"""
    html = ""
    for part in msg.walk() if msg.is_multipart() else [msg]:
        if part.get_content_maintype() != "text" or part.get_filename():
            continue
        try:
            txt = part.get_payload(decode=True).decode(part.get_content_charset() or "utf-8", "replace")
        except Exception:   # noqa: BLE001
            continue
        if part.get_content_subtype() == "plain":
            return txt
        html = html or re.sub(r"<[^>]+>", " ", txt)
    return html


def first_number(text: str):
    """正文里的第一个数（忽略引用的旧邮件：从第一行非空文字开始找）。"""
    m = re.search(r"[-+]?(\d+\.?\d*|\.\d+)([eE][-+]?\d+)?", text or "")
    return float(m.group(0)) if m else None


def same_box(settings: dict) -> bool:
    return (settings.get("imap_same") or "是") == "是"


class Inbox:
    """连接收件箱，只看连接后新到的邮件（按 UID 判断，不改邮件的已读状态）。"""

    def __init__(self, settings: dict, timeout: float = 30):
        self.s, self.timeout = settings, timeout
        self.host = (settings.get("imap_host") or "").strip()
        if not self.host:
            raise MailError("全局设置里没有填接收服务器地址")
        self.enc = settings.get("imap_enc") or "SSL"
        try:
            self.port = int(settings.get("imap_port") or (993 if self.enc == "SSL" else 143))
        except ValueError:
            raise MailError(f"接收端口「{settings.get('imap_port')}」不是数字")
        same = same_box(settings)
        self.user = ((settings.get("smtp_user") if same else settings.get("imap_user")) or "").strip()
        self.pw = load_password("smtp" if same else "imap")
        self.folder = (settings.get("imap_folder") or "INBOX").strip() or "INBOX"
        self.M = None
        self.next_uid = None

    def _connect(self):
        try:
            if self.enc == "SSL":
                M = imaplib.IMAP4_SSL(self.host, self.port, ssl_context=ssl.create_default_context(), timeout=self.timeout)
            else:
                M = imaplib.IMAP4(self.host, self.port, timeout=self.timeout)
                if self.enc == "STARTTLS":
                    M.starttls(ssl.create_default_context())
            if self.user:
                M.login(self.user, self.pw)
            typ, _ = M.select(self._q(self.folder), readonly=True)
            if typ != "OK":
                raise MailError(f"打不开邮件夹「{self.folder}」")
        except imaplib.IMAP4.error as e:
            raise MailError(f"接收服务器拒绝登录或命令（账号、密码/授权码是否正确，邮箱是否开启了 IMAP）：{e}")
        except ssl.SSLError as e:
            raise MailError(f"加密连接失败（SSL 一般是 993，STARTTLS/无 一般是 143）：{e}")
        except (OSError, TimeoutError) as e:
            raise MailError(f"连不上接收服务器 {self.host}:{self.port}：{e}")
        self.M = M

    @staticmethod
    def _q(name: str) -> str:
        return '"' + name.replace('"', '\\"') + '"'

    def _uidnext(self) -> int:
        typ, data = self.M.status(self._q(self.folder), "(UIDNEXT MESSAGES)")
        m = re.search(rb"UIDNEXT (\d+)", b" ".join(x for x in data if isinstance(x, bytes)))
        if typ != "OK" or not m:
            raise MailError("接收服务器没有返回 UIDNEXT")
        return int(m.group(1))

    def start(self) -> dict:
        """连接并记下此刻的位置；之后 poll() 只返回在这之后到的邮件。"""
        self._connect()
        self.next_uid = self._uidnext()
        _, data = self.M.status(self._q(self.folder), "(MESSAGES)")
        m = re.search(rb"MESSAGES (\d+)", b" ".join(x for x in data if isinstance(x, bytes)))
        return {"messages": int(m.group(1)) if m else None, "next_uid": self.next_uid}

    def poll(self) -> list[dict]:
        """取新邮件：[{uid, subject, from, body}]。连接断了会重连一次。"""
        for attempt in (0, 1):
            try:
                if self.M is None:
                    self._connect()
                self.M.select(self._q(self.folder), readonly=True)   # 重新选择，刷新新邮件
                _, data = self.M.uid("SEARCH", None, f"UID {self.next_uid}:*")
                uids = sorted(int(x) for x in (data[0] or b"").split() if int(x) >= self.next_uid)
                out = []
                for u in uids:
                    typ, d = self.M.uid("FETCH", str(u), "(BODY.PEEK[])")
                    raw = next((x[1] for x in d if isinstance(x, tuple)), None)
                    if raw is None:
                        continue
                    msg = email.message_from_bytes(raw)
                    out.append({"uid": u, "subject": _dec(msg.get("Subject")).strip(),
                                "from": email.utils.parseaddr(_dec(msg.get("From")))[1], "body": _body_text(msg)})
                    self.next_uid = u + 1
                return out
            except (imaplib.IMAP4.error, OSError, TimeoutError, ssl.SSLError) as e:
                self.close()
                if attempt:
                    raise MailError(f"读取新邮件失败：{e}")
        return []

    def close(self) -> None:
        if self.M is not None:
            try:
                self.M.logout()
            except Exception:   # noqa: BLE001
                pass
            self.M = None


def allowed_senders(settings: dict) -> list[str]:
    return recipients(settings.get("imap_from") or "")
