from fastapi import FastAPI, UploadFile, File, HTTPException
from fastapi.responses import FileResponse
import os
import json
import uuid
from datetime import datetime

from elasticsearch import Elasticsearch





app = FastAPI()

UPLOAD_DIR = "uploads"
METADATA_FILE = "metadata.json"
INDEX_NAME = "files"

# Create required resources
os.makedirs(UPLOAD_DIR, exist_ok=True)
if not os.path.exists(METADATA_FILE):
    with open(METADATA_FILE, "w") as f:
        json.dump([], f)

@app.on_event("startup")
def setup_elasticsearch():
    global es
    es = Elasticsearch("http://localhost:9200")

    try:
        es.indices.create(
            index=INDEX_NAME,
            body={
                "mappings": {
                    "properties": {
                        "file_id": {"type": "keyword"},
                        "filename": {"type": "text"},
                        "content_type": {"type": "keyword"},
                        "uploaded_at": {"type": "date"}
                    }
                }
            }
        )
        print("Elasticsearch index created")

    except Exception as e:
        # Index already exists OR Elasticsearch still starting
        print("Elasticsearch index already exists or unavailable")

@app.post("/upload")
async def upload_file(file: UploadFile = File(...)):
    file_id = str(uuid.uuid4())
    stored_name = f"{file_id}_{file.filename}"
    file_path = os.path.join(UPLOAD_DIR, stored_name)

    # Save file
    with open(file_path, "wb") as f:
        f.write(await file.read())

    metadata = {
        "id": file_id,
        "original_name": file.filename,
        "stored_name": stored_name,
        "path": file_path,
        "size": os.path.getsize(file_path),
        "content_type": file.content_type,
        "uploaded_at": datetime.utcnow().isoformat()
    }

    # Save metadata locally
    with open(METADATA_FILE, "r+") as f:
        data = json.load(f)
        data.append(metadata)
        f.seek(0)
        json.dump(data, f, indent=4)

    # 🔥 Index into Elasticsearch
    es.index(
        index=INDEX_NAME,
        id=file_id,
        document={
            "file_id": file_id,
            "filename": file.filename,
            "content_type": file.content_type,
            "uploaded_at": metadata["uploaded_at"]
        }
    )

    return {
        "message": "File uploaded & indexed",
        "file_id": file_id
    }


@app.get("/search")
def search_files(q: str):
    result = es.search(
        index=INDEX_NAME,
        query={
            "bool": {
                "should": [
                    {
                        "match_phrase_prefix": {
                            "filename": q
                        }
                    },
                    {
                        "wildcard": {
                            "filename": f"*{q.lower()}*"
                        }
                    }
                ]
            }
        }
    )

    hits = [
        {
            "file_id": hit["_id"],
            "filename": hit["_source"]["filename"],
            "score": hit["_score"]
        }
        for hit in result["hits"]["hits"]
    ]

    return {"query": q, "results": hits}

@app.get("/file/{file_id}")
def get_file(file_id: str):
    with open(METADATA_FILE, "r") as f:
        metadata_list = json.load(f)

    file_meta = next((f for f in metadata_list if f["id"] == file_id), None)

    if not file_meta:
        raise HTTPException(status_code=404, detail="File not found")

    return FileResponse(
        path=file_meta["path"],
        filename=file_meta["original_name"],
        media_type=file_meta["content_type"]
    )


