# Design Websites

Front-end-only design pieces, served as one static site on Render.

- `film-history/`: **A Short History of Film**, an animated intro that runs from the 1878 horse in motion to 2025's iPhone bullet-time rig, then a film-reel gallery (`streamers.html`). Stills load from Wikipedia at runtime. Start at any era with `?era=N`.

No build step: Render publishes the repo root as is (`render.yaml`).

## Film-strip frames (`film-history/frames/`)

For the public-domain eras (1878 to 1928) the film strips show real frames from each film, not stills: one continuous shot per film with a lot of movement, in order, keeping every 2nd to 6th exposure so each frame shows a visible step of the motion (neighbouring exposures look almost identical), 194x138 per frame with a 6 px gutter, tiled into one `.webp` sprite that the strip scrolls and loops. Later eras still load Wikipedia stills.

All sources are from Wikimedia Commons and are public domain in the US (published before 1931).

| Sprite | Film | Source |
|---|---|---|
| `horse.webp` | The Horse in Motion (Muybridge, 1878) | [File:Horse in Motion - Sallie Gardner (animation).webm](https://commons.wikimedia.org/wiki/File:Horse_in_Motion_-_Sallie_Gardner_(animation).webm) |
| `roundhay.webp` | Roundhay Garden Scene (Le Prince, 1888) | [File:Roundhay Garden Scene (1888).webm](https://commons.wikimedia.org/wiki/File:Roundhay_Garden_Scene_(1888).webm) |
| `sneeze.webp` | Fred Ott's Sneeze (Edison, 1894) | [File:Fred Ott's Sneeze (1894).webm](https://commons.wikimedia.org/wiki/File:Fred_Ott%27s_Sneeze_(1894).webm) |
| `dickson.webp` | The Dickson Experimental Sound Film (1894) | [File:The Dickson Experimental Sound Film (1894).Original.webm](https://commons.wikimedia.org/wiki/File:The_Dickson_Experimental_Sound_Film_(1894).Original.webm) |
| `lumiere.webp` | Workers Leaving the Lumière Factory (1895) | [File:La Sortie de l'Usine Lumière à Lyon (le Premier Film) (1895).webm](https://commons.wikimedia.org/wiki/File:La_Sortie_de_l%27Usine_Lumi%C3%A8re_%C3%A0_Lyon_(le_Premier_Film)_(1895).webm) |
| `train.webp` | The Arrival of a Train at La Ciotat (1895) | [File:L'arrivée d'un train à La Ciotat (1895) - frères Lumière.webm](https://commons.wikimedia.org/wiki/File:L%27arriv%C3%A9e_d%27un_train_%C3%A0_La_Ciotat_(1895)_-_fr%C3%A8res_Lumi%C3%A8re.webm) |
| `moon.webp` | A Trip to the Moon (Méliès, 1902) | [File:Le Voyage dans la lune (1902).webm](https://commons.wikimedia.org/wiki/File:Le_Voyage_dans_la_lune_(1902).webm) |
| `robbery.webp` | The Great Train Robbery (Porter, 1903) | [File:The Great Train Robbery (1903).webm](https://commons.wikimedia.org/wiki/File:The_Great_Train_Robbery_(1903).webm) |
| `kid.webp` | The Kid (Chaplin, 1921) | [File:The Kid (1921).webm](https://commons.wikimedia.org/wiki/File:The_Kid_(1921).webm) |
| `nosferatu.webp` | Nosferatu (Murnau, 1922) | [File:Nosferatu (1922).webm](https://commons.wikimedia.org/wiki/File:Nosferatu_(1922).webm) |
| `general.webp` | The General (Keaton, 1926) | [File:The General (1926).webm](https://commons.wikimedia.org/wiki/File:The_General_(1926).webm) |
| `jazz.webp` | The Jazz Singer (Crosland, 1927) | [File:The Jazz Singer (1927).webm](https://commons.wikimedia.org/wiki/File:The_Jazz_Singer_(1927).webm) |
| `willie.webp` | Steamboat Willie (Disney, 1928) | [File:Steamboat Willie (1928) by Walt Disney.webm](https://commons.wikimedia.org/wiki/File:Steamboat_Willie_(1928)_by_Walt_Disney.webm) |

Steamboat Willie entered the US public domain on 1 January 2024. The film is free to use, but Mickey Mouse is still a Disney trademark, so the page uses the frames only as film history and never as branding.
