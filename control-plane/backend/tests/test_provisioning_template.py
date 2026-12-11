"""Sin la plantilla no se crea una base vacía (ADR-027)."""
import unittest
from unittest import mock

from app.services.provisioning_service import ProvisioningError, ProvisioningService


class TestPlantillaObligatoria(unittest.TestCase):
    def test_sin_plantilla_no_crea_base(self):
        with mock.patch("app.services.provisioning_service.psycopg2.connect") as connect:
            cursor = connect.return_value.cursor.return_value
            # no existe la base del cliente, sí el rol, no existe la plantilla
            cursor.fetchone.side_effect = [None, (1,), None]
            with self.assertRaises(ProvisioningError):
                ProvisioningService.create_tenant_database("sofia_tenant_x")
            self.assertFalse([c for c in cursor.execute.call_args_list if "CREATE DATABASE" in c.args[0]])


if __name__ == "__main__":
    unittest.main()
