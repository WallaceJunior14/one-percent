-- Funções do histórico (spec 003, RNF-210). Rodar uma vez por banco, com um usuário que possa
-- criar funções (no Neon, o dono do banco). Idempotente, e não define senha: o autor define
-- depois, com ALTER ROLE ... PASSWORD, direto no banco.
--
--   history_owner   dono do esquema; roda as migrações
--   history_writer  lê e insere; nunca altera nem apaga
--   history_reader  só lê
DO $$
DECLARE
    role_name text;
BEGIN
    FOREACH role_name IN ARRAY ARRAY['history_owner', 'history_writer', 'history_reader'] LOOP
        IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = role_name) THEN
            -- Sem format(): o psycopg interpreta o caractere de porcentagem como marcador de parâmetro.
            EXECUTE 'CREATE ROLE ' || quote_ident(role_name)
                || ' LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION';
        END IF;
    END LOOP;
END
$$;

-- As migrações criam as tabelas como history_owner.
GRANT USAGE, CREATE ON SCHEMA public TO history_owner;
