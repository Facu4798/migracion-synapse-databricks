# Migración de Synapse a Databricks

Proyecto de trabajo: migración de las zonas de datos Raw Data Zone (RDZ) y Curated Data Zone (CDZ) desde Synapse hacia Databricks. El plan vive en Basecamp, no en un PLAN.md.

Basecamp project: Migración de Synapse a Databricks

## Idioma y entrada por voz

- Trabajamos en español (Argentina, voseo). Respondé en español con voseo.
- Le hablo a Claude por voz. Mis mensajes llegan transcritos con **Whisper** en español.
- Whisper comete errores en algunos términos y nombres propios. Antes de actuar sobre un mensaje, hacé inferencia sobre lo que quise decir: corregí palabras mal transcritas por su sonido parecido y reconstruí nombres técnicos.
- Si una frase sigue siendo ambigua incluso después de inferir, preguntá en vez de adivinar, sobre todo si es algo que cambia archivos o Basecamp.

## Convenciones del equipo

- Entornos, con estas abreviaturas (usalas en nombres, descripciones y comentarios):
  - **dv**: desarrollo
  - **in**: integración
  - **qa**: qa
  - **pr**: producción
- Las credenciales van por secrets de GitHub (por environment), nunca en el código.
- El proyecto de trabajo es mucho más grande que el template personal de `databricks_projects/template`: muchos jobs, notebooks y entornos.

## Estructura

- `.github/workflows/`: workflows de GitHub Actions. Hoy solo hay `deploy_jobs.yaml` y `deploy_jobs.py`, copiados del template personal como base. El CI/CD real del trabajo está en la historia de Basecamp "Creación de CI/CD para Databricks".
- `.claude/skills/project_planner/`: skill local para planear el proyecto en Basecamp. Está en `.gitignore`.
