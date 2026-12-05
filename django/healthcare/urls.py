from django.urls import path
from . import views, dental_assessment_views as assessments, patient_registration, patient_record, record_import, patient_suggest

urlpatterns = [
    path("prontuarios/", assessments.assessment_list, name="dental-assessments"),
    path("pacientes/sugestoes/", patient_suggest.patient_suggestions, name="patient-suggestions"),
    path("prontuarios/novo/", assessments.assessment_editor, name="dental-assessment-create"),
    path("prontuarios/<int:pk>/", assessments.assessment_editor, name="dental-assessment-detail"),
    path("prontuarios/paciente/novo/", patient_registration.patient_form, name="dental-patient-create"),
    path("prontuarios/importar-fichas/", record_import.import_sheets, name="dental-record-import"),
    path("prontuarios/paciente/<int:pk>/", patient_record.patient_record, name="dental-patient-record"),
    path("prontuarios/paciente/<int:pk>/arquivos/<int:file_id>/", patient_record.patient_file, name="dental-patient-file"),
    path("prontuarios/paciente/<int:pk>/arquivos/<int:file_id>/miniatura/", patient_record.patient_file_thumb, name="dental-patient-file-thumb"),
    path("prontuarios/paciente/<int:pk>/cadastro/", patient_registration.patient_form, name="dental-patient-edit"),
    path("prontuarios/paciente/<int:pk>/opcoes/", assessments.patient_options, name="dental-assessment-patient-options"),
    path("prontuarios/documento/<int:pk>/", assessments.assessment_document, name="dental-assessment-document"),
    path("paciente/<int:customer_id>/odontograma/",views.dental_chart,name="dental-chart"),
    path("", views.dental_home, name="dental-home"),
    path("evolucao/nova/", views.dental_encounter, name="dental-encounter"),
    path("paciente/<int:customer_id>/", views.dental_patient, name="dental-patient"),
]
