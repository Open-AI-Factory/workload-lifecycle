import test_notebook
from pathlib import Path
import unittest
import yaml
from fastapi import FastAPI
from app.endpoint.notebook import notebook_router


class NotebookOpenApiTests(unittest.TestCase):
    def test_bff_notebook_paths_have_valid_references_and_browser_security(self):
        path = Path(__file__).resolve().parents[2] / "aifactory-afp/backend/apps/bff/src/main/resources/static/openapi/afp-bff.yaml"
        contract = yaml.safe_load(path.read_text())
        def visit(value):
            if isinstance(value, dict):
                if '$ref' in value:
                    ref = value['$ref']
                    self.assertTrue(ref.startswith('#/'))
                    target = contract
                    for part in ref[2:].split('/'):
                        target = target[part.replace('~1', '/').replace('~0', '~')]
                for item in value.values():
                    visit(item)
            elif isinstance(value, list):
                for item in value:
                    visit(item)
        visit(contract)
        for route, methods in contract['paths'].items():
            if not route.startswith('/api/notebook'):
                continue
            for method, operation in methods.items():
                required = {'cookieAuth': []}
                if method not in ('get', 'head'):
                    required['csrfHeader'] = []
                self.assertEqual(operation['security'], [required])
        self.assertIn('201', contract['paths']['/api/notebooks']['post']['responses'])
        self.assertIn('202', contract['paths']['/api/notebooks/{name}']['delete']['responses'])

    def test_wlm_response_schema_excludes_credentials_and_delete_body_is_optional(self):
        app = FastAPI()
        app.include_router(notebook_router)
        contract = app.openapi()
        properties = contract['components']['schemas']['GitDetail']['properties']
        self.assertNotIn('token', properties)
        self.assertNotIn('credentialSecret', properties)
        delete = contract['paths']['/api/notebooks/{notebook_id}']['delete']
        self.assertFalse(delete['requestBody'].get('required', False))


if __name__ == '__main__':
    unittest.main()
