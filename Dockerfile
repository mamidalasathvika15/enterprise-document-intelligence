FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt requirements-ai.txt ./
ARG INSTALL_AI=false
RUN if [ "$INSTALL_AI" = "true" ]; then pip install --no-cache-dir -r requirements-ai.txt; else pip install --no-cache-dir -r requirements.txt; fi
COPY backend backend
COPY frontend frontend
COPY .streamlit .streamlit
COPY sample_documents sample_documents
COPY scripts scripts
ENV EDIA_DATA_DIR=/app/data
EXPOSE 8000 8501
CMD ["python","-m","uvicorn","backend.v3:app","--host","0.0.0.0","--port","8000"]
