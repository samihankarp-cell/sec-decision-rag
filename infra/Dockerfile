# One image, two Lambdas (secrag-agent and secrag-api pick their handler with image_config).
# Build from the repo root:  docker build -f infra/Dockerfile .   (see infra/build_and_push.ps1)
FROM public.ecr.aws/lambda/python:3.13

COPY infra/requirements-lambda.txt ${LAMBDA_TASK_ROOT}/requirements-lambda.txt
RUN pip install --no-cache-dir -r requirements-lambda.txt

# data/ is git-ignored; it is copied in here at build time (see .dockerignore for what is let through)
COPY src ${LAMBDA_TASK_ROOT}/src
COPY config ${LAMBDA_TASK_ROOT}/config
COPY data/parsed_nemo/*.jsonl ${LAMBDA_TASK_ROOT}/data/parsed_nemo/
COPY data/pdfs/*.pdf ${LAMBDA_TASK_ROOT}/data/pdfs/

ENV PYTHONPATH=${LAMBDA_TASK_ROOT}/src \
    SECRAG_PARSED_DIR=parsed_nemo

CMD ["secrag.service.agent_handler.handler"]
