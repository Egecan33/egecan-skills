# Türkçe kullanım rehberi

Egecan's Skills, kodlama ajanları (Claude Code, Codex ve `AGENTS.md` ya da Agent Skills okuyan diğer araçlar) için bir skill kataloğudur. Temel fikri şu: kurulu her skill'in açıklaması her oturumda context'te durur ve yer kaplar. Bu repo o maliyeti küçük tutmak için tasarlandı.

## Ne var?

| Parça | İçerik |
| --- | --- |
| Çalışma anlaşması | Projenizin `AGENTS.md` dosyasına eklenen sekiz kurallık kısa bir blok |
| Essentials paketi | Günlük mühendislik işleri için 6 skill: değişikliği kapsamla, kod tabanını haritala, kök nedeni bul, regresyon testi yaz, diff incele, bitti demeden doğrula |
| RAG paketi | 6 skill: mimari inceleme, chunk denetimi, hibrit arama, retrieval ölçümü, kaynağa dayalı cevap, hata triyajı |
| Ops paketi | 7 skill: Kubernetes pod teşhisi, manifest incelemesi, Dockerfile incelemesi, GitHub Actions sıkılaştırma, PostgreSQL migration incelemesi, kararsız test teşhisi, bilgisayarda bellek şişmesi teşhisi |
| Web paketi | 2 skill: HTML erişilebilirlik denetimi (WCAG 2.2) ve HTTP güvenlik başlıkları ile çerez incelemesi |
| Evidence paketi | Sabitlenmiş açık kaynak araçlar üzerine 7 dar iş akışı |
| Studio paketi | 1 skill: tek ajanın tasarımcı, art director ve geliştirici rolleriyle, bağımsız bir oyun testçisiyle küçük bir oyunu fikirden, kendi karakterleri, nihai görselleri, animasyonları ve seviyeleriyle bitmiş sürüme götürmesi |
| Router | Kataloğu diskte arayıp göreve uyan tek skill'i yükleyen tek bir skill |

RAG ve ops skill'lerinin çoğu, yalnızca Python standart kütüphanesini kullanan bir script ile gelir. Scriptler ağa çıkmaz, başka süreç başlatmaz ve dosya yazmaz. Girdiyi okur, sonucu JSON olarak basar.

## Kurulum

En hafif seçenekten başlayın.

**1. Yalnızca çalışma anlaşması**

```sh
curl -fsSL https://raw.githubusercontent.com/Egecan33/egecan-skills/main/essentials/AGENTS.md >> AGENTS.md
```

**2. Router modu.** Context'te yalnızca bir skill açıklaması durur, gerisi ihtiyaç olunca diskten yüklenir.

```sh
git clone https://github.com/Egecan33/egecan-skills ~/.egecan-skills
python3 ~/.egecan-skills/scripts/install.py router --apply
```

**3. Paketler.** Her gün kullandığınız paketleri doğrudan kurun.

```sh
python3 ~/.egecan-skills/scripts/install.py pack rag ops --apply
```

Codex için `--host codex` ekleyin. `--apply` vermezseniz komut yalnızca ne yapacağını gösterir. Var olan bir klasörün üzerine asla yazmaz. Ayrıntılar [kurulum rehberinde](INSTALLATION.md).

Claude Code'da plugin olarak da kurabilirsiniz:

```text
/plugin install rag --marketplace Egecan33/egecan-skills
```

## Kullanım

Skill'ler göreve göre kendiliğinden devreye girer. Adıyla çağırmak için Claude Code'da `/rag-retrieval-eval`, Codex'te `$rag-retrieval-eval` yazın.

Scriptleri ajan olmadan da çalıştırabilirsiniz. Her skill klasöründe sentetik bir örnek girdi vardır:

```sh
cd ~/.egecan-skills/skills/dockerfile-review
python3 scripts/dockerfile_lint.py assets/Dockerfile.bad
```

Router'ı denemek için:

```sh
python3 ~/.egecan-skills/skills/skill-router/scripts/route.py "pod sürekli yeniden başlıyor, exit code 137"
```

## Neler ölçüldü, neler ölçülmedi?

Repodaki kontroller şunlardır:

```sh
python3 scripts/validate_package.py
python3 scripts/check_fixture.py
python3 scripts/context_budget.py --check
python3 scripts/eval_routing.py --check
python3 -m unittest discover -s tests
```

Bunlar skill sözleşmesini, context bütçesini, scriptlerin doğruluğunu (sentetik girdilerle) ve router'ın arama kalitesini (skill'leri görmeden yazılmış sorgularla) ölçer.

Birim testlerinin ötesinde, 5 Aralık 2026'da şunlar da çalıştırıldı: RAG scriptleri BEIR SciFact ve NFCorpus üzerinde, ops linter'ları 26 açık kaynak depodaki gerçek dosyalarda, pod teşhisi gerçek bir kind kümesinde, evidence paketindeki yedi araç (pgTAP, Schemathesis ve diğerleri) sabitlenmiş sürümleriyle, ve skill'ler Claude Code ile Codex oturumlarında. Sonuçlar README'de, ayrıntılar [doğrulama kaydında](VALIDATION.md).

## Veri ve lisans

Örneklerin hepsi sentetiktir. Gerçek müşteri verisi, erişim anahtarı, kişisel dosya ya da üretim veritabanı kullanmayın. Özgün içerik MIT lisanslıdır. Evidence paketinin dayandığı araçların lisans bildirimleri kendi koşullarıyla ayrıca saklanır.
