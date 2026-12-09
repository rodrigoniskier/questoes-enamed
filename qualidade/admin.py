from django.contrib import admin

from .models import AcessoAuditoria, PrazoEnvio


@admin.register(AcessoAuditoria)
class AcessoAuditoriaAdmin(admin.ModelAdmin):
    list_display = ("criado_em", "usuario_login", "acao", "recurso")
    list_filter = ("acao",)
    search_fields = ("usuario_login", "recurso")
    date_hierarchy = "criado_em"

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(PrazoEnvio)
class PrazoEnvioAdmin(admin.ModelAdmin):
    list_display = ("semestre", "tipo", "data_limite")
    list_filter = ("semestre", "tipo")

    def has_module_permission(self, request):
        return request.user.has_perm("qualidade.gerenciar_configuracao")

    def has_view_permission(self, request, obj=None):
        return request.user.has_perm("qualidade.gerenciar_configuracao")

    def has_add_permission(self, request):
        return request.user.has_perm("qualidade.gerenciar_configuracao")

    def has_change_permission(self, request, obj=None):
        return request.user.has_perm("qualidade.gerenciar_configuracao")

    def has_delete_permission(self, request, obj=None):
        return request.user.has_perm("qualidade.gerenciar_configuracao")
