"""Isola os dados de estudantes em um segundo arquivo SQLite privado.

Chaves estrangeiras não atravessam bancos: o banco privado guarda identificadores inteiros e
a aplicação valida a existência de cada referência na importação.
"""

ALIAS_PRIVADO = "resultados"
APPS_PRIVADOS = frozenset({"resultados"})


class BancoPrivadoRouter:
    def db_for_read(self, model, **hints):
        return ALIAS_PRIVADO if model._meta.app_label in APPS_PRIVADOS else None

    db_for_write = db_for_read

    def allow_relation(self, obj1, obj2, **hints):
        privado1 = obj1._meta.app_label in APPS_PRIVADOS
        privado2 = obj2._meta.app_label in APPS_PRIVADOS
        if privado1 or privado2:
            return privado1 and privado2
        return None

    def allow_migrate(self, db, app_label, model_name=None, **hints):
        if app_label in APPS_PRIVADOS:
            return db == ALIAS_PRIVADO
        if db == ALIAS_PRIVADO:
            return False
        return None
