from fastapi import FastAPI, UploadFile
app = FastAPI()
app.add_middleware(CORSMiddleware, allow_origins=["*"])

@app.post("/upload")
async def upload(file: UploadFile):
    data = await file.read()
    return {"size": len(data)}
