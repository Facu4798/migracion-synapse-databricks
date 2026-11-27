# Databricks notebook source
# Tarea de prueba: genera valores y pasa el total a la siguiente tarea.
dbutils.widgets.text("n", "10")
n = int(dbutils.widgets.get("n"))
total = sum(i * i for i in range(1, n + 1))
print(f"generados {n} valores, suma de cuadrados = {total}")
dbutils.jobs.taskValues.set(key="total", value=total)
