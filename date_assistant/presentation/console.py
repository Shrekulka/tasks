# presentation/console.py

from models.recommendation import (
    AvailabilityStatus,
    FinalRecommendation,
)


class ConsolePresenter:
    """
    Отвечает исключительно за отображение данных в консоли.

    Не обращается к API.
    Не вызывает LLM.
    Не изменяет модели.
    """

    def show_result(self, result: FinalRecommendation, ) -> None:
        show = result.show
        streaming = result.streaming

        print("\n" + "=" * 60)

        print(f"🎬 РЕКОМЕНДАЦИЯ ДЛЯ @{result.username}")

        print("=" * 60)

        # ---------------------------------------
        # LLM
        # ---------------------------------------

        if result.model_name:
            print(f"\n🤖 Модель: {result.model_name}")

        # ---------------------------------------
        # ИНТЕРЕСЫ
        # ---------------------------------------

        print("\n📊 ИНТЕРЕСЫ:")

        if result.interests.topics:
            print("Интересы:", ", ".join(result.interests.topics), )

        if result.interests.preferred_genres:
            print("Жанры:", ", ".join(result.interests.preferred_genres), )

        if result.interests.vibe:
            print("Настроение:", result.interests.vibe, )

        if result.interests.lifestyle_tags:
            print("Стиль жизни:", ", ".join(result.interests.lifestyle_tags), )

        # ---------------------------------------
        # ПЕРВОНАЧАЛЬНАЯ РЕКОМЕНДАЦИЯ
        # ---------------------------------------

        print("\n🍿 ОСНОВНАЯ РЕКОМЕНДАЦИЯ:")

        title_line = show.title

        if show.title_ru:
            title_line += f" / {show.title_ru}"

        print(title_line)

        if show.year is not None:
            print(f"Год: {show.year}")

        if show.genre:
            print(f"Жанр: {show.genre}")

        if show.description:
            print(f"Описание: {show.description}")

        if show.why_recommended:
            print("Почему рекомендован:", show.why_recommended, )

        # ---------------------------------------
        # ПРОВЕРКА СТРИМИНГОВ
        # ---------------------------------------

        print("\n📺 ДОСТУПНОСТЬ:")

        if streaming is None:
            print("⚠️ Проверка доступности не выполнялась.")

        elif streaming.status is AvailabilityStatus.AVAILABLE:

            if streaming.selected_title != show.title:
                print(f"⚠️ «{show.title}» недоступен на выбранных платформах.")
                print("✅ Доступна альтернатива:", streaming.selected_title, )
                print("   (описание и обоснование выше относятся к исходной рекомендации)")
            else:
                print("✅ Основная рекомендация доступна.")

            availability = streaming.selected_availability

            if availability:
                for platform, url in availability.available_on.items():
                    print(f"  ✅ {platform.upper()}: {url or 'доступно'}")

        elif streaming.status is AvailabilityStatus.NOT_AVAILABLE:
            print("⚠️ Основная рекомендация и проверенные альтернативы не доступны на выбранных платформах.")
        else:
            print("❔ Не удалось достоверно определить доступность.")
            for attempt in streaming.attempts:
                if attempt.error_message:
                    print(f"  {attempt.title}: {attempt.error_message}")

        # ---------------------------------------
        # АЛЬТЕРНАТИВЫ
        # ---------------------------------------

        if show.alternatives:
            print("\n🔄 АЛЬТЕРНАТИВЫ:")

            for index, title in enumerate(show.alternatives, start=1, ):
                print(f"  {index}. {title}")

        print("\n" + "=" * 60)
