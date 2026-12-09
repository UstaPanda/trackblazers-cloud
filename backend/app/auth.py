from dataclasses import dataclass
from typing import Any

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import PyJWKClient

from app.config import Settings

security = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class AuthenticatedUser:
    oid: str
    name: str
    email: str
    tenant_id: str


class EntraTokenVerifier:
    """Cryptographically verifies Microsoft Entra ID Bearer JWTs via JWKS."""

    def __init__(self, tenant_id: str, client_id: str, jwks_client: PyJWKClient | None = None):
        self.tenant_id = tenant_id
        self.client_id = client_id
        jwks_tenant = tenant_id or "common"
        self.jwks_url = f"https://login.microsoftonline.com/{jwks_tenant}/discovery/v2.0/keys"
        self._jwks_client = jwks_client or PyJWKClient(self.jwks_url, cache_keys=True)

    def _valid_audiences(self) -> list[str]:
        if not self.client_id:
            return []
        return [self.client_id, f"api://{self.client_id}"]

    def _valid_issuers(self, token_tid: str | None) -> set[str]:
        tid = self.tenant_id or (token_tid or "")
        if not tid:
            return set()
        return {
            f"https://login.microsoftonline.com/{tid}/v2.0",
            f"https://sts.windows.net/{tid}/",
        }

    def verify(self, token: str) -> AuthenticatedUser:
        if not self.client_id:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="ENTRA_CLIENT_ID is not configured on the backend.",
            )
        try:
            signing_key = self._jwks_client.get_signing_key_from_jwt(token)
            claims: dict[str, Any] = jwt.decode(
                token,
                signing_key.key,
                algorithms=["RS256"],
                audience=self._valid_audiences(),
                options={
                    "verify_signature": True,
                    "verify_exp": True,
                    "verify_aud": True,
                    "verify_iss": False,  # Verified explicitly below for v1/v2 Entra issuers
                },
            )
        except jwt.ExpiredSignatureError as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Entra ID token has expired.",
            ) from exc
        except jwt.PyJWTError as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=f"Invalid Entra ID token: {exc}",
            ) from exc

        issuer = str(claims.get("iss", ""))
        token_tid = str(claims.get("tid", ""))
        allowed_issuers = self._valid_issuers(token_tid)
        if issuer not in allowed_issuers:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Untrusted Entra ID token issuer.",
            )

        if self.tenant_id and token_tid and token_tid != self.tenant_id:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Token tenant does not match configured Entra tenant.",
            )

        oid = str(claims.get("oid") or claims.get("sub") or "")
        if not oid:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Token missing subject/oid claim.",
            )

        email = str(
            claims.get("preferred_username")
            or claims.get("upn")
            or claims.get("email")
            or "steward@trackblazers.cloud"
        )
        name = str(claims.get("name") or email.split("@")[0])

        return AuthenticatedUser(
            oid=oid,
            name=name,
            email=email,
            tenant_id=token_tid or self.tenant_id,
        )


_verifier_instance: EntraTokenVerifier | None = None


def get_token_verifier() -> EntraTokenVerifier:
    global _verifier_instance
    if _verifier_instance is None:
        settings = Settings.from_env()
        _verifier_instance = EntraTokenVerifier(
            tenant_id=settings.entra_tenant_id,
            client_id=settings.entra_client_id,
        )
    return _verifier_instance


def require_auth(
    credentials: HTTPAuthorizationCredentials | None = Depends(security),
    verifier: EntraTokenVerifier = Depends(get_token_verifier),
) -> AuthenticatedUser:
    if credentials is None or credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing Microsoft Entra ID Bearer token.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return verifier.verify(credentials.credentials)
