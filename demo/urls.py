from django.urls import path

from . import views

urlpatterns = [
    path("", views.home, name="home"),
    path("deck/", views.deck, name="deck"),
    path("deck/live", views.deck_live, name="deck_live"),
    path("portal/", views.portal, name="portal"),
    path("portal/signin", views.portal_signin, name="portal_signin"),
    path("portal/engine", views.portal_engine, name="portal_engine"),
    path("portal/send", views.portal_send, name="portal_send"),
    path("portal/choose", views.portal_choose, name="portal_choose"),
    path("teams/", views.teams, name="teams"),
    path("teams/identity", views.teams_identity, name="teams_identity"),
    path("teams/task/<int:pk>/claim", views.task_claim, name="task_claim"),
    path("teams/review/<int:pk>/decide", views.review_decide, name="review_decide"),
    path("batch/", views.batch_page, name="batch"),
    path("batch/start", views.batch_start, name="batch_start"),
    path("batch/worker/<int:pk>/stop", views.batch_stop_worker, name="batch_stop_worker"),
    path("batch/revoke", views.batch_revoke, name="batch_revoke"),
    path("batch/restore", views.batch_restore, name="batch_restore"),
    path("batch/redteam", views.batch_redteam, name="batch_redteam"),
    path("anypoint/", views.anypoint_page, name="anypoint"),
    path("anypoint/probe/<str:name>", views.anypoint_probe, name="anypoint_probe"),
    path("runs/", views.runs, name="runs"),
    path("runs/<uuid:pk>/", views.run_detail, name="run_detail"),
    path("runs/<uuid:pk>/export.zip", views.run_export, name="run_export"),
    path("export/session.zip", views.session_export, name="session_export"),
    path("latency/", views.latency, name="latency"),
    path("registry/", views.registry_page, name="registry"),
    path("registry/override", views.registry_override, name="registry_override"),
    path("registry/reset", views.registry_reset, name="registry_reset"),
]
