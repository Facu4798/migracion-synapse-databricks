# Databricks notebook source
# Tarea de prueba: recibe el total de la tarea anterior y lo valida.
dbutils.widgets.text("env", "")
dbutils.widgets.text("upstream", "")
env = dbutils.widgets.get("env")
upstream = int(dbutils.widgets.get("upstream"))
assert upstream > 0, "upstream debe ser positivo"
print(f"validando en {env}: upstream={upstream}")
dbutils.jobs.taskValues.set(key="ok", value="true")
