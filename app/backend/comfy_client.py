"""Minimal ComfyUI HTTP API client with queue polling and image upload."""
import json
import time
import uuid
from pathlib import Path
import httpx
from config import COMFYUI_URL


class ComfyClient:
    def __init__(self, base_url: str = None):
        self.base_url = (base_url or COMFYUI_URL).rstrip('/')
        self.timeout = httpx.Timeout(30.0, read=600.0)

    def health(self) -> bool:
        try:
            r = httpx.get(f'{self.base_url}/system_stats', timeout=5.0)
            return r.status_code == 200
        except Exception:
            return False

    def upload_image(self, path: Path) -> str:
        with open(path, 'rb') as f:
            r = httpx.post(
                f'{self.base_url}/upload/image',
                files={'image': (path.name, f, 'image/png')},
                timeout=self.timeout,
            )
            r.raise_for_status()
            return r.json()['name']

    def load_workflow(self, name: str) -> dict:
        p = Path(__file__).parent / 'workflows' / name
        return json.loads(p.read_text(encoding='utf-8'))

    @staticmethod
    def _inject(workflow: dict, values: dict) -> dict:
        """Replace values by node title or by explicit 'id:field' key."""
        wf = json.loads(json.dumps(workflow))
        for key, val in values.items():
            if ':' in key:
                node_id, field = key.split(':', 1)
                node = wf.get(node_id)
                if node and 'inputs' in node:
                    node['inputs'][field] = val
                    continue
            for node in wf.values():
                if isinstance(node, dict) and node.get('_title') == key:
                    node['inputs'][list(node['inputs'].keys())[0]] = val
                    break
        return wf

    def run(self, workflow: dict, values: dict = None, poll_interval: float = 1.5):
        wf = self._inject(workflow, values or {})
        client_id = uuid.uuid4().hex
        payload = {'prompt': wf, 'client_id': client_id}
        r = httpx.post(f'{self.base_url}/prompt', json=payload, timeout=self.timeout)
        r.raise_for_status()
        prompt_id = r.json()['prompt_id']
        deadline = time.time() + 1800
        while time.time() < deadline:
            h = httpx.get(f'{self.base_url}/history/{prompt_id}', timeout=10.0)
            if h.status_code == 200 and h.json().get(prompt_id):
                return h.json()[prompt_id]
            time.sleep(poll_interval)
        raise TimeoutError(f'ComfyUI prompt {prompt_id} timed out')

    @staticmethod
    def outputs_of(history: dict) -> list:
        files = []
        for node in history.get('outputs', {}).values():
            for key in ('images', 'gifs', 'videos'):
                for item in node.get(key, []) or []:
                    files.append(item)
        return files

    def download(self, item: dict, dest: Path) -> Path:
        params = {
            'filename': item['filename'],
            'subfolder': item.get('subfolder', ''),
            'type': item.get('type', 'output'),
        }
        r = httpx.get(f'{self.base_url}/view', params=params, timeout=self.timeout)
        r.raise_for_status()
        dest.write_bytes(r.content)
        return dest
