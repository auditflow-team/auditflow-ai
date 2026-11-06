"""Search service core for the operational DB: read-only corpus loading and hit assembly.

Reuses the pure STEP 2 retrieval code (``rag_step2.retriever`` / ``ranking`` / ``scope`` / ``tokenizer``).
It never writes to any database and does not relax the experiment-DB guard in ``rag_step1``/``rag_step2``.
"""
