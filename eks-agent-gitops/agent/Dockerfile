FROM public.ecr.aws/docker/library/python:3.12-slim
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY ops_agent ./ops_agent
USER 65534:65534
ENTRYPOINT ["python", "-m", "ops_agent"]
CMD ["watch"]
