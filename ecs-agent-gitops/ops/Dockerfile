# reconciler 와 ops_agent 를 한 이미지에 담는다. 실행할 모듈은 command 로 고른다.
#   reconciler: python -m reconciler apply
#   ops-agent : python -m ops_agent watch
FROM public.ecr.aws/docker/library/python:3.12-slim
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY reconciler ./reconciler
COPY ops_agent ./ops_agent
USER 65534:65534
ENTRYPOINT ["python", "-m"]
CMD ["reconciler", "apply"]
