#!/usr/bin/env python

# modified from https://docs.figshare.com/v3/#doc-section-v3-upload-example

import hashlib
import json
import os
import requests
import sys
import time
from requests.exceptions import HTTPError

FIGSHARE_TOKEN = os.environ.get("FIGSHARE_TOKEN")
CHANGED_FILES = os.environ.get("CHANGED_FILES", "")
PR_TITLE = os.environ.get("PR_TITLE", "GitHub Automation Upload")
HEADERS = {"Authorization": f"token {FIGSHARE_TOKEN}"}
BASE_URL = "https://api.figshare.com/v3/{endpoint}"
CHUNK_SIZE = 1048576

def raw_issue_request(method, url, data=None, binary=False):
    if data is not None and not binary:
        data = json.dumps(data)
    response = requests.request(method, url, headers=HEADERS, data=data)
    try:
        response.raise_for_status()
        try:
            data = json.loads(response.content)
        except ValueError:
            data = response.content
    except HTTPError as error:
        raise ValueError(f"{method} {url} -> {error} - {response.text}") from error
    return data

def issue_request(method, endpoint, *args, **kwargs):
    return raw_issue_request(method, BASE_URL.format(endpoint=endpoint), *args, **kwargs)

def create_item(fields, authors):
    data = {"item_type_id": 3, "fields": fields} # 3 = dataset
    result = issue_request("POST", "account/items", data=data)
    item_id = raw_issue_request("GET", result["location"])["id"]
    # creator automatically added as author, replace with actual authors
    issue_request("PUT", f"account/items/{item_id}/authors", data={"authors": authors})
    result = raw_issue_request("GET", result["location"])
    return item_id, result

def get_file_check_data(file_name):
    with open(file_name, 'rb') as fin:
        md5 = hashlib.md5()
        size = 0
        data = fin.read(CHUNK_SIZE)
        while data:
            size += len(data)
            md5.update(data)
            data = fin.read(CHUNK_SIZE)
        return md5.hexdigest(), size

def initiate_new_upload(item_id, file_name):
    md5, size = get_file_check_data(file_name)
    data = {"name": os.path.basename(file_name), "md5": md5, "size": size}
    result = issue_request("POST", f"account/items/{item_id}/files", data=data)
    return raw_issue_request("GET", result["location"])

def complete_upload(item_id, file_id):
    issue_request('POST', f"account/items/{item_id}/files/{file_id}")

def upload_parts(file_info, file_name):
    result = raw_issue_request("GET", file_info["upload_url"])
    with open(file_name, "rb") as fin:
        for part in result["parts"]:
            upload_part(file_info, fin, part)

def upload_part(file_info, stream, part):
    url = f"{file_info['upload_url']}/{part['partNo']}"
    stream.seek(part["startOffset"])
    data = stream.read(part["endOffset"] - part["startOffset"] + 1)
    raw_issue_request("PUT", url, data=data, binary=True)

def upload_file(item_id, file_name):
    file_info = initiate_new_upload(item_id, file_name)
    upload_parts(file_info, file_name)
    complete_upload(item_id, file_info["id"])

def publish_item(item_id):
    issue_request("POST", f"account/items/{item_id}/publish")
    for _ in range(3):
        time.sleep(3)
        item = issue_request("GET", f"account/items/{item_id}")
        doi = item.get("doi")
        if doi:
            return doi
    print("    No DOI found. Item after publishing:\n\n" + json.dumps(item, indent=2))
    sys.exit(1)

def main():
    print("Fetching data…")
    changed_files = [f.strip() for f in CHANGED_FILES.split(" ") if f.strip()]
    existing_files = [f for f in changed_files if os.path.exists(f)]
    json_files = [f for f in existing_files if f.endswith(".json")]
    if not json_files:
        sys.exit(f"No added .json submission found in CHANGED_FILES: {CHANGED_FILES!r}")
    target_json = json_files[0]
    supporting_files = [f for f in existing_files if f != target_json]
    with open(target_json, "r", encoding="utf-8") as file:
        article_data = json.load(file)
    authors = [{"first_name": f"{a['firstName']}", "last_name": f"{a['lastName']}", "orcid_id": a["orcid"]}
               for a in article_data["submissionDetails"]["authors"]]
    fields = {
        "title": f"Equine Assay Registry: {PR_TITLE}",
        "description": "Data upload via GitHub Actions for original Equine Assay Registry contribution.",
        "keywords": ["assay validation", "equine"],
        "licence": {
          "id": 1,
          "value": 1,
          "name": "CC BY 4.0",
          "url": "https://creativecommons.org/licenses/by/4.0/"
        },
        "categories": [
          {
            "id": 24097,
            "title": "Veterinary medicine (excl. urology)",
            "parent_id": 24076,
            "path": "/23812/24076/24097",
            "source_id": "300907",
            "taxonomy_id": 100
          }
        ]
    }

    print("Creating item…")
    try:
        item_id, item = create_item(fields, authors)
    except ValueError:
        print("Item creation or author attribution failed!")
        raise

    for sf in [target_json] + supporting_files:
        print(f"Uploading file: {sf}")
        upload_file(item_id, sf)

    print("Publishing item…")
    doi = publish_item(item_id)
    print(f"    DOI minted successfully: {doi}")

    article_data["submissionDetails"]["doi"] = doi
    with open(target_json, "w", encoding="utf-8") as f:
        json.dump(article_data, f, indent=4)
    print(f"    Updated {target_json} with new DOI.")

if __name__ == '__main__':
    main()

