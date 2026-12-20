"""Ties the OTP maths to the database and the audit log."""
from otp.otp import generate_secret, verify_hotp, verify_totp_step
from storage.db import Database
from storage.logs import Logger


class OTPService:
    def __init__(self, db: Database, logger: Logger = None):
        self.db = db
        self.log = logger or Logger(db)

    def enroll(self, user_id: int, kind: str) -> str:
        """Create and store a secret. Show it to the user once (e.g. as a QR code)."""
        secret = generate_secret()
        self.db.save_otp_secret(user_id, kind, secret)
        return secret

    def verify(self, user_id: int, kind: str, code: str) -> bool:
        kind = kind.upper()
        row = self.db.get_otp_secret(user_id, kind)
        if row is None:
            self.log.log_otp(user_id, False, kind)
            return False

        if kind == "HOTP":
            matched = verify_hotp(row["secret"], code, row["counter"])
            ok = matched is not None
            if ok:
                # move past the used counter so the same code can't be replayed
                self.db.set_hotp_counter(user_id, matched + 1)
        else:
            step = verify_totp_step(row["secret"], code)
            # accept only a step newer than the last one used: a code works once
            ok = step is not None and step > row["last_step"]
            if ok:
                self.db.set_totp_last_step(user_id, step)

        self.log.log_otp(user_id, ok, kind)
        return ok