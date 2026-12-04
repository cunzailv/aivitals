def build_index(store, docs, embedding):
    chunks = split_text(docs, chunk_size=800)
    store.add_documents(chunks)

def search(store, query_embedding, top_k=5):
    return store.similarity_search(query_embedding, k=top_k)
