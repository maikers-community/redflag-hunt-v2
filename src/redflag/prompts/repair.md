---
name: repair
role: any
purpose: Ask once more when an answer was not JSON that fits the schema of its prompt.
inputs: problem, answer
outputs: the outputs of the prompt whose answer could not be used
version: 1
last_evaluation: none yet (the benchmark arrives with milestone D3)
---
This file has no instructions of its own. Its message is appended to the message of the prompt whose answer could not be used, and the instructions of that prompt stay in force. Nothing of this paragraph is sent.
---USER---
Your previous answer could not be used.
Problem: {{problem}}
Previous answer:
{{answer}}

Answer again. Return only JSON that follows the schema exactly.
