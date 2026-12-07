from django.urls import re_path

from .views import LoadView

# Подключается как path('api/', include('scheduling.urls'))
urlpatterns = [
    re_path(r'^load/?$', LoadView.as_view()),
]
