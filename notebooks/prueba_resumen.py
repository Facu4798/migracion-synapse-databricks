# Databricks notebook source
# Tarea de prueba: resume la corrida con el parámetro env.
dbutils.widgets.text("env", "")
env = dbutils.widgets.get("env")
print(f"resumen para {env}: pipeline de prueba completo, VERSION 2 (update verificado)")
