FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
RUN pip install --no-cache-dir httpx==0.29.0 sympy==1.14.0 numpy==2.3.4
COPY msgboard /opt/board/msgboard
COPY message_board.py /opt/board/
COPY --chmod=755 legion-tool /usr/local/bin/
ENV PYTHONPATH=/opt/board HOME=/app OPENBLAS_NUM_THREADS=1
WORKDIR /app
USER 10001
CMD ["sleep","2400"]
