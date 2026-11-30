"""Génère le corpus de DÉMONSTRATION (data/seed/) et la table d'ingrédients (data/ingredients.csv).

Le corpus seed est écrit à la main (recettes classiques, texte original) pour que le projet
tourne tout de suite, hors-ligne. Pour le rendu, remplacez-le par le vrai corpus :
    python scripts/build_corpus.py
"""
import csv, json
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"
SEED = DATA / "seed"
SEED.mkdir(parents=True, exist_ok=True)

# name, aliases, price_eur, per(kg|l|piece), density_g_ml, piece_g, allergens, staple
ING = [
 ("tomate","tomates;tomate cerise",2.8,"kg","",120,"",0),
 ("oignon","oignons",1.6,"kg","",110,"",0),
 ("ail","gousse d'ail;gousses d'ail;gousse",8.0,"kg","",5,"",0),
 ("pomme de terre","pommes de terre;patate",1.4,"kg","",150,"",0),
 ("carotte","carottes",1.3,"kg","",80,"",0),
 ("courgette","courgettes",2.5,"kg","",250,"",0),
 ("aubergine","aubergines",3.2,"kg","",300,"",0),
 ("poivron","poivrons;poivron rouge",3.8,"kg","",200,"",0),
 ("poireau","poireaux",2.9,"kg","",200,"",0),
 ("champignon","champignons;champignons de paris",5.5,"kg","",20,"",0),
 ("épinards","épinard;epinards",4.5,"kg","","","",0),
 ("chou-fleur","chou fleur",2.4,"kg","",800,"",0),
 ("potiron","courge;potimarron;citrouille",2.2,"kg","","","",0),
 ("haricots verts","haricot vert",4.8,"kg","","","",0),
 ("concombre","concombres",1.2,"piece","",350,"",0),
 ("citron","citrons",2.6,"kg","",100,"",0),
 ("pomme","pommes",2.5,"kg","",180,"",0),
 ("banane","bananes",2.0,"kg","",120,"",0),
 ("oeuf","oeufs;œuf;œufs;oeuf frais",0.35,"piece","",60,"oeufs",0),
 ("lait","lait demi-écrémé;lait entier",1.1,"l",1.03,"","lait",0),
 ("beurre","beurre doux",9.5,"kg",0.91,"","lait",0),
 ("crème fraîche","crème;creme fraiche;crème épaisse",5.0,"l",1.0,"","lait",0),
 ("fromage râpé","gruyère râpé;emmental râpé;fromage rape",9.0,"kg","","","lait",0),
 ("mozzarella","",7.0,"kg","",125,"lait",0),
 ("yaourt","yaourt nature;yaourts;yaourt nature",0.3,"piece","",125,"lait",0),
 ("farine","farine de blé;farine t55",1.2,"kg",0.55,"","gluten",0),
 ("sucre","sucre en poudre;sucre semoule",1.5,"kg",0.85,"","",0),
 ("levure chimique","levure",12.0,"kg","","","",0),
 ("pâtes","pates;spaghetti;penne;coquillettes;tagliatelles",1.6,"kg","","","gluten",0),
 ("riz","riz long;riz basmati",2.2,"kg",0.85,"","",0),
 ("pain","baguette;pain rassis;pain de mie",0.9,"piece","",250,"gluten",0),
 ("lentilles","lentilles vertes",3.2,"kg","","","",0),
 ("pois chiches","pois chiche",2.8,"kg","","","",0),
 ("tomates concassées","tomates concassees;sauce tomate;coulis de tomate",1.8,"kg","","","",0),
 ("poulet","blanc de poulet;filet de poulet",9.5,"kg","",150,"",0),
 ("lardons","lardon;lardons fumés",10.0,"kg","","","",0),
 ("jambon","jambon blanc",12.0,"kg","",45,"",0),
 ("saumon","pavé de saumon;filet de saumon",22.0,"kg","",150,"poisson",0),
 ("thon","thon en boîte;thon au naturel",10.0,"kg","","","poisson",0),
 ("boeuf haché","boeuf hache;viande hachée;steak haché",11.0,"kg","","","",0),
 ("huile d'olive","huile;huile d olive",9.0,"l",0.91,"","",1),
 ("vinaigre","vinaigre de vin",2.5,"l",1.01,"","",1),
 ("moutarde","",5.0,"kg","","","moutarde",1),
 ("sel","sel fin;gros sel",0.8,"kg",1.2,"","",1),
 ("poivre","poivre noir",25.0,"kg","","","",1),
 ("herbes de provence","herbes",30.0,"kg","","","",1),
 ("cannelle","",40.0,"kg","","","",1),
 ("eau","",0.0015,"l",1.0,"","",1),
 ("bouillon","bouillon cube;cube de bouillon",0.15,"piece","",10,"",0),
 ("chocolat","chocolat noir;chocolat pâtissier",9.0,"kg","","","",0),
 ("miel","",9.0,"kg",1.4,"","",0),
 ("noix","noix de grenoble",12.0,"kg","","","fruits à coque",0),
 ("amandes","poudre d'amandes;amande",14.0,"kg","","","fruits à coque",0),
]
with open(DATA / "ingredients.csv", "w", newline="", encoding="utf-8") as f:
    w = csv.writer(f)
    w.writerow(["name","aliases","price_eur","per","density_g_ml","piece_g","allergens","staple"])
    w.writerows(ING)

def R(id, title, servings, ings, steps):
    return {"id": id, "title": title, "servings": servings,
            "ingredients": [{"name": n, "qty": q, "unit": u} for n, q, u in ings],
            "steps": steps, "source": "seed-demo", "url": "", "license": "texte original de démonstration"}

RECIPES = [
 R("omelette-au-fromage","Omelette au fromage",2,[("oeuf",4,"piece"),("fromage râpé",40,"g"),("beurre",10,"g"),("sel",1,"pincée"),("poivre",1,"pincée")],
   ["Battre les oeufs avec le sel et le poivre.","Faire fondre le beurre dans une poêle chaude et verser les oeufs.","Quand l'omelette prend, ajouter le fromage râpé, plier et servir."]),
 R("pates-carbonara","Pâtes à la carbonara",4,[("pâtes",400,"g"),("lardons",200,"g"),("oeuf",3,"piece"),("fromage râpé",80,"g"),("poivre",1,"pincée")],
   ["Cuire les pâtes dans l'eau bouillante salée.","Faire revenir les lardons à sec.","Mélanger oeufs, fromage et poivre, puis verser sur les pâtes égouttées hors du feu avec les lardons."]),
 R("ratatouille","Ratatouille",4,[("aubergine",2,"piece"),("courgette",2,"piece"),("poivron",2,"piece"),("tomate",4,"piece"),("oignon",1,"piece"),("ail",2,"gousse"),("huile d'olive",3,"cuillère à soupe"),("herbes de provence",1,"cuillère à café")],
   ["Couper tous les légumes en dés.","Faire revenir l'oignon et l'ail dans l'huile d'olive, puis ajouter les aubergines, courgettes et poivrons.","Ajouter les tomates et les herbes, couvrir et laisser mijoter 40 minutes."]),
 R("soupe-de-potiron","Soupe de potiron",4,[("potiron",800,"g"),("pomme de terre",200,"g"),("oignon",1,"piece"),("crème fraîche",10,"cl"),("bouillon",1,"piece"),("sel",1,"pincée"),("poivre",1,"pincée")],
   ["Éplucher et couper le potiron, les pommes de terre et l'oignon.","Cuire 25 minutes dans 1 litre d'eau avec le cube de bouillon.","Mixer, ajouter la crème fraîche, saler et poivrer."]),
 R("gratin-de-pommes-de-terre","Gratin de pommes de terre",4,[("pomme de terre",1000,"g"),("crème fraîche",25,"cl"),("lait",25,"cl"),("ail",1,"gousse"),("fromage râpé",100,"g"),("beurre",20,"g")],
   ["Éplucher et trancher finement les pommes de terre.","Frotter un plat à l'ail et le beurrer, disposer les pommes de terre.","Verser le mélange lait et crème, parsemer de fromage et cuire 1 heure à 180 °C."]),
 R("crepes","Crêpes",4,[("farine",250,"g"),("oeuf",3,"piece"),("lait",50,"cl"),("beurre",30,"g"),("sucre",1,"cuillère à soupe"),("sel",1,"pincée")],
   ["Mélanger la farine, le sucre et le sel, puis ajouter les oeufs.","Verser le lait peu à peu et ajouter le beurre fondu.","Laisser reposer 1 heure puis cuire les crêpes dans une poêle chaude."]),
 R("clafoutis-aux-pommes","Clafoutis aux pommes",6,[("pomme",4,"piece"),("oeuf",3,"piece"),("farine",80,"g"),("sucre",80,"g"),("lait",25,"cl"),("beurre",20,"g")],
   ["Éplucher les pommes et les couper en lamelles.","Mélanger oeufs, sucre, farine puis le lait.","Disposer les pommes dans un plat beurré, verser la pâte et cuire 35 minutes à 180 °C."]),
 R("riz-au-lait","Riz au lait",4,[("riz",150,"g"),("lait",100,"cl"),("sucre",80,"g")],
   ["Faire bouillir le riz 2 minutes puis l'égoutter.","Le cuire 30 minutes à feu doux dans le lait en remuant.","Ajouter le sucre en fin de cuisson et laisser refroidir."]),
 R("gateau-au-yaourt","Gâteau au yaourt",6,[("yaourt",1,"piece"),("sucre",200,"g"),("farine",300,"g"),("levure chimique",11,"g"),("oeuf",3,"piece"),("huile d'olive",12,"cl")],
   ["Mélanger le yaourt, le sucre et les oeufs.","Ajouter la farine, la levure et l'huile.","Cuire 35 minutes à 180 °C dans un moule beurré."]),
 R("gateau-au-chocolat","Gâteau au chocolat",6,[("chocolat",200,"g"),("beurre",150,"g"),("sucre",100,"g"),("oeuf",4,"piece"),("farine",50,"g")],
   ["Faire fondre le chocolat et le beurre au bain-marie.","Ajouter le sucre, les oeufs un à un, puis la farine.","Cuire 25 minutes à 180 °C, le coeur doit rester fondant."]),
 R("quiche-lorraine","Quiche lorraine",6,[("farine",250,"g"),("beurre",125,"g"),("oeuf",3,"piece"),("lardons",200,"g"),("crème fraîche",20,"cl"),("lait",10,"cl"),("fromage râpé",100,"g")],
   ["Sabler la farine et le beurre, ajouter un peu d'eau pour former la pâte et l'étaler dans un moule.","Faire revenir les lardons et les répartir sur le fond.","Verser le mélange oeufs, crème, lait et fromage, cuire 35 minutes à 180 °C."]),
 R("salade-de-pates-au-thon","Salade de pâtes au thon",4,[("pâtes",250,"g"),("thon",150,"g"),("tomate",2,"piece"),("concombre",1,"piece"),("huile d'olive",2,"cuillère à soupe"),("vinaigre",1,"cuillère à soupe"),("moutarde",1,"cuillère à café")],
   ["Cuire les pâtes puis les refroidir sous l'eau froide.","Couper les tomates et le concombre en dés.","Mélanger avec le thon émietté et la vinaigrette huile, vinaigre, moutarde."]),
 R("poulet-roti-aux-carottes","Poulet rôti aux carottes",4,[("poulet",600,"g"),("carotte",400,"g"),("oignon",1,"piece"),("huile d'olive",2,"cuillère à soupe"),("herbes de provence",1,"cuillère à café")],
   ["Couper les carottes et l'oignon, les disposer dans un plat avec l'huile.","Poser le poulet dessus et parsemer d'herbes de provence.","Cuire 45 minutes à 200 °C en arrosant régulièrement."]),
 R("curry-de-pois-chiches","Curry de pois chiches",4,[("pois chiches",400,"g"),("tomates concassées",400,"g"),("oignon",1,"piece"),("ail",2,"gousse"),("riz",300,"g"),("huile d'olive",2,"cuillère à soupe")],
   ["Faire revenir l'oignon et l'ail dans l'huile.","Ajouter les pois chiches égouttés et les tomates concassées, mijoter 20 minutes.","Servir avec le riz cuit à l'eau."]),
 R("soupe-poireaux-pommes-de-terre","Soupe de poireaux et pommes de terre",4,[("poireau",3,"piece"),("pomme de terre",3,"piece"),("beurre",20,"g"),("eau",1,"l"),("crème fraîche",10,"cl")],
   ["Faire suer les poireaux émincés dans le beurre.","Ajouter les pommes de terre en cubes et l'eau, cuire 25 minutes.","Mixer et ajouter la crème fraîche."]),
 R("lentilles-aux-lardons","Lentilles aux lardons",4,[("lentilles",300,"g"),("lardons",150,"g"),("carotte",2,"piece"),("oignon",1,"piece"),("bouillon",1,"piece")],
   ["Faire revenir les lardons, l'oignon et les carottes en dés.","Ajouter les lentilles, le bouillon et couvrir d'eau.","Cuire 30 minutes à feu doux."]),
 R("gratin-de-chou-fleur","Gratin de chou-fleur",4,[("chou-fleur",1,"piece"),("lait",50,"cl"),("beurre",40,"g"),("farine",40,"g"),("fromage râpé",100,"g")],
   ["Cuire les bouquets de chou-fleur 10 minutes à l'eau.","Préparer une béchamel avec beurre, farine et lait.","Napper le chou-fleur, parsemer de fromage et gratiner 20 minutes."]),
 R("pizza-maison","Pizza maison",4,[("farine",300,"g"),("eau",18,"cl"),("levure chimique",7,"g"),("tomates concassées",200,"g"),("mozzarella",1,"piece"),("jambon",100,"g"),("huile d'olive",2,"cuillère à soupe")],
   ["Pétrir la farine, l'eau, la levure et une cuillère d'huile, laisser lever 1 heure.","Étaler la pâte, garnir de tomates concassées, jambon et mozzarella.","Cuire 15 minutes à 220 °C."]),
 R("pain-perdu","Pain perdu",4,[("pain",1,"piece"),("lait",25,"cl"),("oeuf",2,"piece"),("sucre",2,"cuillère à soupe"),("beurre",20,"g")],
   ["Couper le pain rassis en tranches.","Battre les oeufs avec le lait et le sucre, y tremper les tranches.","Les faire dorer au beurre des deux côtés."]),
 R("omelette-aux-epinards","Omelette aux épinards",3,[("oeuf",6,"piece"),("épinards",300,"g"),("fromage râpé",50,"g"),("beurre",10,"g")],
   ["Faire tomber les épinards au beurre.","Battre les oeufs, les verser sur les épinards.","Ajouter le fromage et cuire jusqu'à ce que l'omelette soit prise."]),
 R("pates-saumon-epinards","Pâtes au saumon et aux épinards",4,[("pâtes",300,"g"),("saumon",300,"g"),("épinards",200,"g"),("crème fraîche",20,"cl"),("citron",1,"piece")],
   ["Cuire les pâtes.","Poêler le saumon en dés avec les épinards, ajouter la crème et le jus de citron.","Mélanger avec les pâtes égouttées."]),
 R("smoothie-banane","Smoothie à la banane",2,[("banane",2,"piece"),("lait",25,"cl"),("miel",1,"cuillère à soupe"),("yaourt",1,"piece")],
   ["Éplucher les bananes.","Mixer avec le lait, le yaourt et le miel jusqu'à obtenir une texture lisse."]),
 R("compote-de-pommes","Compote de pommes",4,[("pomme",6,"piece"),("sucre",2,"cuillère à soupe"),("cannelle",1,"cuillère à café"),("eau",10,"cl")],
   ["Éplucher et couper les pommes.","Cuire 20 minutes à couvert avec l'eau, le sucre et la cannelle.","Écraser à la fourchette."]),
 R("gratin-de-courgettes","Gratin de courgettes",4,[("courgette",800,"g"),("oeuf",2,"piece"),("crème fraîche",10,"cl"),("fromage râpé",80,"g"),("ail",1,"gousse")],
   ["Couper les courgettes en rondelles et les faire revenir avec l'ail.","Mélanger oeufs, crème et la moitié du fromage, verser sur les courgettes.","Parsemer du reste de fromage et cuire 30 minutes à 180 °C."]),
 R("riz-aux-legumes","Riz aux légumes",4,[("riz",300,"g"),("carotte",2,"piece"),("courgette",1,"piece"),("oignon",1,"piece"),("huile d'olive",2,"cuillère à soupe")],
   ["Couper les légumes en petits dés et les faire revenir dans l'huile.","Ajouter le riz, le faire nacrer puis couvrir de deux fois son volume d'eau.","Cuire 15 minutes à couvert."]),
 R("hachis-parmentier","Hachis parmentier",4,[("boeuf haché",500,"g"),("pomme de terre",800,"g"),("oignon",1,"piece"),("lait",10,"cl"),("beurre",30,"g"),("fromage râpé",50,"g")],
   ["Cuire les pommes de terre et les écraser avec le lait et le beurre.","Faire revenir l'oignon et la viande hachée.","Monter en couches, parsemer de fromage et gratiner 25 minutes."]),
 R("houmous","Houmous",4,[("pois chiches",400,"g"),("citron",1,"piece"),("ail",1,"gousse"),("huile d'olive",4,"cuillère à soupe")],
   ["Égoutter les pois chiches.","Mixer avec le jus de citron, l'ail et l'huile d'olive jusqu'à obtenir une crème lisse."]),
 R("salade-de-pommes-de-terre","Salade de pommes de terre",4,[("pomme de terre",800,"g"),("oignon",1,"piece"),("vinaigre",1,"cuillère à soupe"),("moutarde",1,"cuillère à café"),("huile d'olive",3,"cuillère à soupe")],
   ["Cuire les pommes de terre à l'eau, les éplucher et les couper en rondelles.","Ajouter l'oignon émincé et la vinaigrette moutarde, vinaigre, huile.","Servir tiède."]),
]
with open(SEED / "recipes.jsonl", "w", encoding="utf-8") as f:
    for r in RECIPES:
        f.write(json.dumps(r, ensure_ascii=False) + "\n")

# Fiches produits au format Open Food Facts. VALEURS INDICATIVES DE DÉMO (demo=true) :
# build_corpus.py les remplace par de vraies fiches OFF.
FOODS = [
 ("pates-spaghetti","Spaghetti (pâtes sèches)","A","gluten",350,1.5,3.0,12.0,0.01,"Se conserve plusieurs années au sec, mention DDM (à consommer de préférence avant)."),
 ("riz-long","Riz long grain","A","",350,0.8,0.5,7.0,0.01,"Se conserve plusieurs années au sec, mention DDM."),
 ("lait-demi-ecreme","Lait demi-écrémé UHT","A","lait",46,1.6,4.8,3.2,0.1,"Après ouverture, 3 jours au réfrigérateur. Non ouvert : plusieurs mois (DDM)."),
 ("yaourt-nature","Yaourt nature","A","lait",55,1.5,4.5,4.0,0.1,"DLC à respecter ; souvent encore bon quelques jours après la date s'il est resté au froid (DDM selon les produits)."),
 ("farine-ble-t55","Farine de blé T55","A","gluten",340,1.2,1.5,10.0,0.01,"Se conserve environ un an au sec, à l'abri de l'humidité."),
 ("lentilles-vertes","Lentilles vertes (sèches)","A","",330,1.5,2.0,25.0,0.02,"Se conservent plusieurs années au sec."),
 ("pois-chiches-conserve","Pois chiches en conserve","A","",120,2.5,0.5,7.0,0.6,"Une fois la boîte ouverte, 2 à 3 jours au frais dans un récipient fermé."),
 ("tomates-concassees-conserve","Tomates concassées en conserve","A","",25,0.2,4.0,1.3,0.1,"Une fois la boîte ouverte, 2 à 3 jours au frais dans un récipient fermé."),
 ("thon-naturel-conserve","Thon au naturel en conserve","A","poisson",110,1.0,0.0,25.0,0.8,"Une fois ouverte, 2 jours au frais dans un récipient fermé."),
 ("lardons-fumes","Lardons fumés","D","",250,20.0,0.5,16.0,2.2,"DLC à respecter ; se congèlent très bien."),
 ("creme-fraiche-epaisse","Crème fraîche épaisse","D","lait",290,30.0,2.8,2.2,0.1,"Après ouverture, 3 à 5 jours au réfrigérateur."),
 ("fromage-rape-gruyere","Fromage râpé (type gruyère)","D","lait",380,29.0,0.5,28.0,1.2,"Se congèle sans problème ; après ouverture, à consommer sous quelques jours."),
 ("chocolat-noir-70","Chocolat noir 70 %","E","",570,42.0,28.0,8.0,0.01,"Se conserve plusieurs mois dans un endroit frais et sec."),
 ("beurre-doux","Beurre doux","D","lait",740,82.0,0.6,0.7,0.02,"Se congèle ; DLC à respecter."),
]
with open(SEED / "foods.jsonl", "w", encoding="utf-8") as f:
    for id, name, ns, all_, kcal, fat, sug, prot, salt, keep in FOODS:
        f.write(json.dumps({"id": id, "name": name, "nutriscore": ns, "allergens": [a for a in all_.split(";") if a],
            "nutrition_100g": {"kcal": kcal, "fat_g": fat, "sugars_g": sug, "protein_g": prot, "salt_g": salt},
            "storage": keep, "source": "seed-demo (valeurs indicatives, à remplacer par Open Food Facts)", "url": "", "demo": True},
            ensure_ascii=False) + "\n")
print(len(RECIPES), "recettes,", len(FOODS), "fiches,", len(ING), "ingrédients")
