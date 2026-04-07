import mysql.connector

def get_connection(db_name):
    return mysql.connector.connect(
        host="10.11.13.219",
        user="root",
        password="Sigma0145",
        database=db_name
    )