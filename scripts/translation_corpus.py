"""Test sentences for `benchmark_translation.py`.

Five Chinese master sentences (the references), each written out by hand in the twelve other
game languages. They cover the kinds of line the game has: a short greeting, a long speech, a
question, an emotional outburst, and fantasy lore. The Chinese master is what the translation
should come out as, so it doubles as a reference for a rough automatic quality score.

These are ordinary human translations written for this benchmark, not game text. Proper
nouns use the game's usual English names, the way the game's own localisations do.
"""

from __future__ import annotations

# category -> the Chinese reference
REFERENCES: dict[str, str] = {
    "short": "旅行者，欢迎来到蒙德！",
    "long": "我听说城外的山丘上出现了一些奇怪的魔物，骑士团正在调查此事，如果你愿意帮忙的话，请先去找琴团长报到，她一定会很高兴见到你的。",
    "question": "你知道通往龙脊雪山的路怎么走吗？",
    "emotional": "太好了！我们终于找到你了，我真的好担心你！",
    "fantasy": "元素之力在七神的庇佑下流转，只有拥有神之眼的人才能驾驭它。",
}

# game language code -> category -> sentence
CORPUS: dict[str, dict[str, str]] = {
    "en": {
        "short": "Welcome to Mondstadt, Traveler!",
        "long": "I heard some strange monsters have appeared on the hills outside the city. The Knights are investigating, so if you'd like to help, please report to Captain Jean first. She will be very happy to see you.",
        "question": "Do you know how to get to Dragonspine?",
        "emotional": "Great! We finally found you. I was really worried about you!",
        "fantasy": "The power of the elements flows under the protection of the Seven Archons. Only those who hold a Vision can wield it.",
    },
    "ja": {
        "short": "旅人、モンドへようこそ！",
        "long": "街の外の丘に奇妙な魔物が現れたと聞きました。西風騎士団が調査していますので、もしお手伝いいただけるなら、まずジン団長のところへ報告に行ってください。きっと喜んでくれるはずです。",
        "question": "ドラゴンスパインへの行き方を知っていますか？",
        "emotional": "よかった！やっと見つけたよ。本当に心配してたんだから！",
        "fantasy": "元素の力は七神の加護のもとを巡っています。神の目を持つ者だけがそれを操れるのです。",
    },
    "ko": {
        "short": "여행자님, 몬드에 오신 것을 환영합니다!",
        "long": "도시 밖 언덕에 이상한 마물들이 나타났다고 들었어요. 기사단이 조사 중이니, 도와주실 마음이 있다면 먼저 진 단장님께 보고하러 가세요. 분명 반가워하실 거예요.",
        "question": "드래곤스파인으로 가는 길을 알고 계세요?",
        "emotional": "다행이다! 드디어 찾았어요. 정말 걱정했다고요!",
        "fantasy": "원소의 힘은 칠신의 가호 아래 흐르며, 신의 눈을 가진 사람만이 그것을 다룰 수 있습니다.",
    },
    "ru": {
        "short": "Добро пожаловать в Мондштадт, путешественник!",
        "long": "Я слышал, что на холмах за городом появились странные монстры. Рыцари расследуют это, так что, если хотите помочь, сначала доложите капитану Джинн. Она будет очень рада вас видеть.",
        "question": "Ты знаешь, как добраться до Драконьего хребта?",
        "emotional": "Отлично! Мы наконец-то нашли тебя. Я так за тебя переживал!",
        "fantasy": "Сила стихий течёт под защитой Семерых архонтов. Только обладатель Глаза бога может управлять ею.",
    },
    "fr": {
        "short": "Bienvenue à Mondstadt, voyageur !",
        "long": "J'ai entendu dire que d'étranges monstres sont apparus sur les collines à l'extérieur de la ville. Les chevaliers enquêtent, alors si vous voulez aider, allez d'abord vous présenter à la capitaine Jean. Elle sera ravie de vous voir.",
        "question": "Sais-tu comment aller à l'Épine du Dragon ?",
        "emotional": "Super ! On t'a enfin trouvé. J'étais vraiment inquiet pour toi !",
        "fantasy": "Le pouvoir des éléments circule sous la protection des Sept Archontes. Seuls ceux qui possèdent une Vision peuvent le maîtriser.",
    },
    "de": {
        "short": "Willkommen in Mondstadt, Reisender!",
        "long": "Ich habe gehört, dass auf den Hügeln vor der Stadt seltsame Monster aufgetaucht sind. Die Ritter untersuchen die Sache. Wenn du helfen möchtest, melde dich zuerst bei Großmeisterin Jean. Sie wird sich bestimmt freuen, dich zu sehen.",
        "question": "Weißt du, wie man zum Drachenrückgrat kommt?",
        "emotional": "Toll! Wir haben dich endlich gefunden. Ich habe mir wirklich Sorgen um dich gemacht!",
        "fantasy": "Die Kraft der Elemente fließt unter dem Schutz der Sieben Archonten. Nur wer ein Auge Gottes besitzt, kann sie beherrschen.",
    },
    "es": {
        "short": "¡Bienvenido a Mondstadt, viajero!",
        "long": "He oído que han aparecido monstruos extraños en las colinas a las afueras de la ciudad. Los caballeros lo están investigando, así que, si quieres ayudar, preséntate primero ante la capitana Jean. Seguro que se alegrará de verte.",
        "question": "¿Sabes cómo llegar a Dragonspine?",
        "emotional": "¡Genial! Por fin te hemos encontrado. ¡Estaba muy preocupado por ti!",
        "fantasy": "El poder de los elementos fluye bajo la protección de los Siete Arcontes. Solo quien posee una Visión puede dominarlo.",
    },
    "pt": {
        "short": "Bem-vindo a Mondstadt, viajante!",
        "long": "Ouvi dizer que monstros estranhos apareceram nas colinas fora da cidade. Os cavaleiros estão investigando, então, se quiser ajudar, apresente-se primeiro à capitã Jean. Ela ficará muito feliz em ver você.",
        "question": "Você sabe como chegar a Dragonspine?",
        "emotional": "Que bom! Finalmente encontramos você. Eu estava muito preocupado com você!",
        "fantasy": "O poder dos elementos flui sob a proteção dos Sete Arcontes. Somente quem possui uma Visão pode controlá-lo.",
    },
    "th": {
        "short": "ยินดีต้อนรับสู่มอนด์สตัดท์ นักเดินทาง!",
        "long": "ฉันได้ยินมาว่ามีมอนสเตอร์แปลก ๆ ปรากฏตัวบนเนินเขานอกเมือง อัศวินกำลังสืบสวนเรื่องนี้อยู่ ถ้าคุณอยากช่วย ให้ไปรายงานตัวกับหัวหน้าอัศวินจีนก่อน เธอต้องดีใจมากที่ได้เจอคุณแน่ ๆ",
        "question": "คุณรู้ไหมว่าต้องไปดราก้อนสไปน์ยังไง?",
        "emotional": "ดีจังเลย! ในที่สุดเราก็หาคุณเจอแล้ว ฉันเป็นห่วงคุณมากจริง ๆ นะ!",
        "fantasy": "พลังแห่งธาตุไหลเวียนภายใต้การปกป้องของเทพทั้งเจ็ด มีเพียงผู้ที่มีวิชั่นเท่านั้นที่ควบคุมมันได้",
    },
    "id": {
        "short": "Selamat datang di Mondstadt, Traveler!",
        "long": "Aku dengar ada monster aneh muncul di bukit di luar kota. Para ksatria sedang menyelidikinya, jadi kalau kamu mau membantu, laporlah dulu kepada Kapten Jean. Dia pasti akan senang bertemu denganmu.",
        "question": "Apakah kamu tahu jalan menuju Dragonspine?",
        "emotional": "Syukurlah! Akhirnya kami menemukanmu. Aku benar-benar khawatir padamu!",
        "fantasy": "Kekuatan elemen mengalir di bawah perlindungan Tujuh Archon. Hanya mereka yang memiliki Vision yang dapat mengendalikannya.",
    },
    "vi": {
        "short": "Chào mừng đến Mondstadt, Nhà Lữ Hành!",
        "long": "Tôi nghe nói có những con quái vật lạ xuất hiện trên đồi ngoài thành phố. Các hiệp sĩ đang điều tra, nên nếu bạn muốn giúp thì hãy đến báo cáo với Đoàn trưởng Jean trước. Cô ấy chắc chắn sẽ rất vui khi gặp bạn.",
        "question": "Bạn có biết đường đến Dragonspine không?",
        "emotional": "Tuyệt quá! Cuối cùng chúng tôi cũng tìm thấy bạn. Tôi đã lo cho bạn lắm đấy!",
        "fantasy": "Sức mạnh nguyên tố lưu chuyển dưới sự bảo hộ của Thất Thần. Chỉ người sở hữu Vision mới có thể điều khiển nó.",
    },
    "tr": {
        "short": "Mondstadt'a hoş geldin, Gezgin!",
        "long": "Şehrin dışındaki tepelerde garip canavarlar belirdiğini duydum. Şövalyeler olayı araştırıyor, bu yüzden yardım etmek istersen önce Kaptan Jean'e rapor ver. Seni gördüğüne çok sevinecektir.",
        "question": "Dragonspine'a nasıl gidileceğini biliyor musun?",
        "emotional": "Harika! Sonunda seni bulduk. Senin için gerçekten çok endişelendim!",
        "fantasy": "Elementlerin gücü Yedi Arkon'un koruması altında akar. Onu yalnızca bir Vision sahibi kontrol edebilir.",
    },
}
