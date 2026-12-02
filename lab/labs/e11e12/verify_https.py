"""Verify a deployed HTTPS gateway without disabling certificate validation or logging tokens."""
import argparse
import hashlib
import json
from pathlib import Path
import ssl
import urllib.error
import urllib.request
from urllib.parse import urlsplit


def verify(base, credentials, job_id):
    context = ssl.create_default_context()

    def call(path, token=None, payload=None):
        headers = {'Content-Type': 'application/json'}
        if token:
            headers['Authorization'] = 'Bearer ' + token
        req = urllib.request.Request(base.rstrip('/') + path, headers=headers,
            data=json.dumps(payload).encode() if payload is not None else None)
        try:
            with urllib.request.urlopen(req, context=context, timeout=15) as response:
                return response.status, response.read(), dict(response.headers)
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read(), dict(exc.headers)

    status, raw, _ = call('/health')
    assert status == 200 and json.loads(raw)['status'] == 'ok'
    assert call('/v1/jobs/' + job_id)[0] == 401
    assert call('/v1/jobs', payload={})[0] == 401
    token = credentials['A07_API_TOKEN']
    status, raw, _ = call('/v1/jobs/' + job_id, token)
    assert status == 200
    job = json.loads(raw)
    assert job['job_id'] == job_id and job['status'] == 'SUCCEEDED'
    assert call('/v1/jobs', token, payload={})[0] == 400
    report = job['output']['artifacts']['report.json']
    suffix = report['uri'][len('artifact://'):]
    status, raw, headers = call('/v1/artifacts/' + suffix, token)
    assert status == 200
    sha = hashlib.sha256(raw).hexdigest()
    assert sha == report['sha256'] == headers['X-Artifact-Sha256']
    status, via_reader, _ = call('/read/' + credentials['A07_ARTIFACT_TOKEN'] + '/' + suffix)
    assert status == 200 and via_reader == raw
    assert call('/read/invalid/' + suffix)[0] == 401
    return {'passed': True, 'tls_certificate_validation': True, 'health': 200,
            'unauthenticated_control': 401, 'authenticated_job_query': 200,
            'authenticated_post_validation': 400, 'report_hash_matches': True,
            'capability_download_matches': True, 'job_id': job_id, 'report_sha256': sha}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url', required=True)
    parser.add_argument('--credentials', type=Path, required=True)
    parser.add_argument('--job-id', required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    if urlsplit(args.url).scheme != 'https':
        parser.error('--url must use https')
    result = verify(args.url, json.loads(args.credentials.read_text()), args.job_id)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open('x', encoding='utf-8') as output:
        json.dump(result, output, ensure_ascii=False, indent=2)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
