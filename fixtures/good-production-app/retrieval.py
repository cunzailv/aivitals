def search(vectorstore, query_embedding, tenant_id, reranker):
    hits = vectorstore.similarity_search(query_embedding, filter={"tenant_id": tenant_id}, k=40)
    return reranker.rerank(query_embedding, hits)[:5]
