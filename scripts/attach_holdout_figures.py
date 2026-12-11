"""Attach organized high-resolution publisher figures to imported paper jobs."""
import argparse
import json
from pathlib import Path

from backend import paper_jobs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--jobs-root', type=Path, required=True)
    parser.add_argument('--download-root', type=Path, required=True)
    parser.add_argument('--import-manifest', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()

    imported = json.loads(args.import_manifest.read_text(encoding='utf-8'))
    results = []
    for row in imported.get('results', []):
        if row.get('action') not in ('imported', 'already_imported'):
            continue
        code = row['candidate_id']
        job_id = row.get('job_id')
        if not job_id:
            results.append({
                'candidate_id': code,
                'status': 'missing_job_id',
            })
            continue
        source = args.download_root / code / 'organized'
        result = paper_jobs.attach_external_figures(
            args.jobs_root,
            job_id,
            source,
        )
        results.append({
            'candidate_id': code,
            'job_id': job_id,
            **result,
        })
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps({
            'schema': 'tifigure-holdout-figure-attachment/1',
            'results': results,
        }, ensure_ascii=False, indent=2) + '\n',
        encoding='utf-8',
    )
    print(json.dumps({
        'attached': sum(not result.get('reused', False) for result in results),
        'reused': sum(result.get('reused', False) for result in results),
        'images': sum(result.get('images', 0) for result in results),
        'output': str(args.output),
    }, ensure_ascii=False))


if __name__ == '__main__':
    main()
