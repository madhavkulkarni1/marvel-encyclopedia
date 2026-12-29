from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration for API, retrieval, ingestion, and telemetry."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "marvel-encyclopedia-rag"
    app_env: str = "dev"
    log_level: str = "INFO"

    # Dataset
    csv_dir: Path = Path(".")
    cast_chunk_size: int = 15

    # Ollama
    ollama_base_url: str = "http://localhost:11434"
    ollama_embed_model: str = "nomic-embed-text"
    ollama_chat_model: str = "qwen3.5:4b"
    ollama_num_ctx: int = 4096
    ollama_temperature: float = 0.1
    ollama_reasoning: bool = False
    ollama_timeout_sec: float = 120.0

    # Qdrant
    qdrant_url: str = "http://localhost:6333"
    qdrant_collection: str = "marvel_catalog_v1"
    qdrant_vector_size: int = 768

    # OpenSearch
    opensearch_url: str = "http://localhost:9200"
    opensearch_index: str = "marvel_catalog_v1"
    opensearch_username: str = ""
    opensearch_password: str = ""
    opensearch_verify_certs: bool = False

    # Redis
    redis_url: str = "redis://localhost:6379/0"
    redis_embed_ttl_sec: int = 86400
    redis_resp_ttl_sec: int = 3600
    rate_limit_requests: int = 100
    rate_limit_window_sec: int = 60

    # Kafka
    kafka_bootstrap_servers: str = "localhost:9092"
    kafka_topic_raw: str = "rag.csv.raw"
    kafka_topic_normalized: str = "rag.docs.normalized"
    kafka_topic_indexed: str = "rag.docs.indexed"
    kafka_topic_dlq: str = "rag.dlq"
    kafka_consumer_group: str = "marvel-rag-ingestor"

    # Retrieval & Typo Tolerance
    retrieval_top_k_per_store: int = 15
    retrieval_final_top_k: int = 5
    rrf_k: int = 60
    typo_fallback_os_score_threshold: float = 1.5
    typo_fallback_qdrant_score_threshold: float = 0.55

    # Security
    rag_admin_token: str = ""
    max_request_body_bytes: int = 16384

    # OpenTelemetry
    otel_service_name: str = "marvel-rag-api"
    otel_exporter_otlp_endpoint: str = ""


def get_settings() -> Settings:
    return Settings()
