-- Extensiones de la base de vectores (solo al crearla)
CREATE EXTENSION IF NOT EXISTS "pgcrypto";   -- gen_random_uuid()
CREATE EXTENSION IF NOT EXISTS "vector";     -- tipo VECTOR e índices HNSW (pgvector)
