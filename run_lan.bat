@echo off
echo Starting Django Server on 0.0.0.0:8000...
echo Access from other devices using: http://192.168.1.4:8000
python manage.py runserver 0.0.0.0:8000
