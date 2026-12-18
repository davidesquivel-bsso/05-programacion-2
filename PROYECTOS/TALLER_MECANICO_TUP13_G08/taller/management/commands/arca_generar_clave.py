from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Genera la clave privada y el pedido de certificado (CSR) que hay que subir a ARCA para obtener el certificado."

    def add_arguments(self, parser):
        parser.add_argument("--alias", default="taller", help="Nombre corto, sin espacios (ej. taller)")
        parser.add_argument("--cuit", default=settings.ARCA_CUIT)
        parser.add_argument("--nombre", default=settings.ARCA_RAZON_SOCIAL or settings.TALLER_NOMBRE)
        parser.add_argument("--destino", default=str(Path(settings.BASE_DIR) / "certificados"))

    def handle(self, *args, **o):
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
        from cryptography.x509.oid import NameOID

        cuit = "".join(c for c in o["cuit"] if c.isdigit())
        if len(cuit) != 11:
            raise CommandError("Indicá el CUIT (11 dígitos) con --cuit o en ARCA_CUIT del .env.")
        alias = "".join(c for c in o["alias"] if c.isalnum() or c in "-_") or "taller"
        carpeta = Path(o["destino"])
        carpeta.mkdir(parents=True, exist_ok=True)
        key_path, csr_path = carpeta / f"{alias}.key", carpeta / f"{alias}.csr"
        if key_path.exists():
            raise CommandError(f"Ya existe {key_path}. No se pisa para no perder la clave del certificado actual.")
        clave = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        csr = (x509.CertificateSigningRequestBuilder().subject_name(x509.Name([
            x509.NameAttribute(NameOID.COUNTRY_NAME, "AR"),
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, o["nombre"][:60]),
            x509.NameAttribute(NameOID.COMMON_NAME, alias),
            x509.NameAttribute(NameOID.SERIAL_NUMBER, f"CUIT {cuit}"),
        ])).sign(clave, hashes.SHA256()))
        key_path.write_bytes(clave.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL,
                                                 serialization.NoEncryption()))
        try:
            key_path.chmod(0o600)
        except OSError:
            pass
        csr_path.write_bytes(csr.public_bytes(serialization.Encoding.PEM))
        self.stdout.write(self.style.SUCCESS(f"Listo.\n  Clave privada (NO la compartas): {key_path}\n  Pedido de certificado:          {csr_path}"))
        self.stdout.write("Subí el archivo .csr a ARCA (ver README, paso 3), descargá el .crt y guardalo en la misma carpeta.")
