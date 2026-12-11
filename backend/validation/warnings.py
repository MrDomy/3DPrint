OVERHANG_WARNING = (
    'В текущей ориентации есть нависания более 45°. '
    'Проверьте в слайсере, где нужны поддержки.'
)


def thin_wall_warning(thickness_mm, threshold_mm, technology):
    thickness = f'{thickness_mm:.4f}'.rstrip('0').rstrip('.').replace('.', ',')
    threshold = f'{threshold_mm:g}'.replace('.', ',')
    return (
        f'Возможны тонкие стенки. По замерам сетки — от {thickness} мм '
        f'при пороге {threshold} мм для {technology}. Проверьте модель в слайсере.'
    )


def multibody_warning(body_count, model_format):
    if model_format.upper().lstrip('.') == '3MF':
        return f'В модели несколько отдельных тел ({body_count}). Услуга «Сборка» не выбрана.'
    return (
        f'В модели несколько отдельных тел ({body_count}). '
        'Проверьте, что они должны печататься отдельно. Для услуги «Сборка» нужен файл 3MF.'
    )
