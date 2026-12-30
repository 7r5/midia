"""Saber quién entró por Cloudflare Access. No basta la cabecera: se comprueba la firma de Cloudflare."""
import logging
import re

import jwt

log = logging.getLogger("midia.acceso")


class Acceso:
    def __init__(self, equipo, aud, correos, llaves=None):
        """equipo: https://NOMBRE.cloudflareaccess.com. correos: {correo: persona}."""
        self.equipo = equipo.strip().rstrip("/")
        if self.equipo and not self.equipo.startswith("https://"):
            self.equipo = f"https://{self.equipo}"
        self.aud = aud.strip()
        self.correos = {c.strip().lower(): p for c, p in correos.items() if c.strip()}
        self.activo = bool(self.equipo and self.aud and self.correos)
        if self.activo and not re.fullmatch(r"https://[a-z0-9-]+\.cloudflareaccess\.com", self.equipo):
            raise SystemExit("ACCESO_EQUIPO debe ser NOMBRE.cloudflareaccess.com")
        self.llaves = llaves or (jwt.PyJWKClient(f"{self.equipo}/cdn-cgi/access/certs", lifespan=3600, timeout=8,
                                                 headers={"User-Agent": "midia"}) if self.activo else None)

    def persona(self, credencial):
        """1, 2 o None. Cualquier duda es None: entonces hace falta la clave."""
        if not self.activo or not credencial:
            return None
        try:
            datos = jwt.decode(credencial, self.llaves.get_signing_key_from_jwt(credencial).key, algorithms=["RS256"],
                               audience=self.aud, issuer=self.equipo, options={"require": ["exp", "iat", "aud", "iss"]})
        except (jwt.PyJWTError, ValueError) as e:
            log.warning("Entrada por Cloudflare rechazada: %s", type(e).__name__)
            return None
        return self.correos.get(str(datos.get("email", "")).lower())
