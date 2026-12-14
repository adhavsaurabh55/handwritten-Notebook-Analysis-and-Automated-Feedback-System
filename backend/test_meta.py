
from llama_cpp import Llama
import time

start=time.time()

llm=Llama(
    model_path="models/gguf/meta_autograde_Q4_K_M.gguf",
    n_ctx=2048,
    n_threads=2,
    n_batch=128,
    n_gpu_layers=0,
    verbose=False
)

print("Meta model loaded successfully")

response=llm.create_chat_completion(
    messages=[
        {
            "role":"system",
            "content":"You are an answer evaluation assistant. Evaluate student answers and return marks and feedback in JSON."
        },
        {
            "role":"user",
            "content":"""
Question: Why did the parrot want to leave the golden cage?

Reference answer: The parrot wanted freedom and wanted to fly in the open sky.

Student answer: The parrot wanted freedom and wanted to fly outside.

Maximum marks: 2

Evaluate the answer and return marks and feedback.
"""
        }
    ],
    temperature=0.0,
    max_tokens=256,
    response_format={"type":"json_object"}
)

print(response["choices"][0]["message"]["content"])
print("Total time:",round(time.time()-start,2),"seconds")

llm.close()
