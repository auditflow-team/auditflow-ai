"""Clone stopped userflow volumes and start an isolated stack on 8156/55516.

Inherits secrets in process memory; prints no environment values. Never starts
or mutates the reference stack. Existing output names cause an abort.
"""
import json
import os
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[2]
PREFIX = 'auditflow-simple-final-20261116'


def docker(*args, env=None):
    out = subprocess.run(['docker', *args], check=True, capture_output=True, text=True, env=env)
    return out.stdout.strip()


def inspect(name):
    return json.loads(docker('inspect', name))[0]


def main():
    backend = inspect('auditflow-quf-backend-1')
    database = inspect('auditflow-quf-db-1')
    assert not database['State']['Running'], 'Reference DB must remain stopped for consistent copy'
    names = docker('ps', '-a', '--format', '{{.Names}}').splitlines()
    volumes = docker('volume', 'ls', '--format', '{{.Name}}').splitlines()
    assert not any(n.startswith(PREFIX) for n in names + volumes), 'Refusing to reuse existing final stack'
    docker('network', 'create', PREFIX)
    for suffix, source in [('pgdata', 'auditflow-quf_pgdata'), ('uploads', 'auditflow-quf_uploads')]:
        target = PREFIX + '_' + suffix
        docker('volume', 'create', target)
        docker('run', '--rm', '-v', source + ':/source:ro', '-v', target + ':/target',
               'alpine:3.20', 'sh', '-c', 'cp -a /source/. /target/')
        print('Cloned isolated ' + suffix, flush=True)
    db_env = dict(v.split('=', 1) for v in database['Config']['Env'] if '=' in v)
    env = {**os.environ, **db_env}
    docker('run', '-d', '--name', PREFIX + '-db', '--network', PREFIX, '--network-alias', 'db',
           '-p', '127.0.0.1:55516:5432', '-e', 'POSTGRES_USER', '-e', 'POSTGRES_PASSWORD', '-e', 'POSTGRES_DB',
           '-v', PREFIX + '_pgdata:/var/lib/postgresql/data', database['Config']['Image'], env=env)
    b_env = dict(v.split('=', 1) for v in backend['Config']['Env'] if '=' in v)
    b_env.update(EVIDENCE_ANSWER_LOCAL_URL='http://host.docker.internal:11434',
                 EVIDENCE_ANSWER_LOCAL_TIMEOUT_S='600', EVIDENCE_ANSWER_ENABLED='true',
                 PYTHONPATH='/app/ai:/app/backend', PYTHONDONTWRITEBYTECODE='1')
    assert b_env.get('TYPESAFE_API_KEY') and b_env.get('OPENAI_API_KEY')
    args = ['run', '-d', '--name', PREFIX + '-backend', '--network', PREFIX,
            '-p', '127.0.0.1:8156:8000', '-v', str(ROOT / 'backend') + ':/app/backend:ro',
            '-v', str(ROOT / 'ai') + ':/app/ai:ro',
            '-v', str(ROOT / 'infra/e2e/simple_final_backend.py') + ':/verify/backend.py:ro',
            '-v', PREFIX + '_uploads:/app/backend/dummy_data/uploads']
    output = ROOT / 'storage/final-integration-20261116'
    output.mkdir(parents=True, exist_ok=True)
    args += ['-v', str(output) + ':/artifacts']
    for mount in backend['Mounts']:
        if mount['Destination'] == '/models/hf':
            args += ['-v', mount['Source'] + ':/models/hf:ro']
    for key in b_env:
        args += ['-e', key]
    args += [backend['Config']['Image'], 'python', '/verify/backend.py']
    docker(*args, env={**os.environ, **b_env})
    print('Started isolated backend on 127.0.0.1:8156; DB on 55516', flush=True)


if __name__ == '__main__':
    main()
