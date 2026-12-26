# On Windows, step by step

## 1. Python

Open PowerShell (Windows key, then type `powershell`) and type:

```powershell
python --version
```

With `Python 3.8` or later, go on. If not, install it from [python.org](https://www.python.org/downloads/) and tick **Add Python to PATH** in the first window of the installer, then open a new PowerShell.

## 2. The program

With [Git](https://git-scm.com/):

```powershell
git clone https://github.com/amen-hadded/list-scraper.git
```

Without Git: on the [page of the project](https://github.com/amen-hadded/list-scraper), choose **Code**, then **Download ZIP**, and extract it.

Then, from the folder of the project:

```powershell
cd list-scraper
```

```powershell
python -m pip install .
```

## 3. The first list

```powershell
list-scraper
```

A page opens in your browser. Keep PowerShell open while you use it, and press Ctrl+C in it to stop.

The files are saved in your downloads. With the page in French, they are ready for a French Excel: semicolons, and commas in the numbers.

## If something goes wrong

**`list-scraper` is not recognized.** The folder where Python puts its commands is not in your PATH. This does the same and always works:

```powershell
python -m list_scraper
```

To add the folder to your PATH once and for all, run `add_to_path.bat`, then sign out of Windows and back in.

**`python` is not recognized.** Install Python again, with **Add Python to PATH** ticked.

**A site does not show its list to programs.** Choose **Open the site**: it opens in Chrome or Edge, and you answer what it asks. Or choose **Look elsewhere**.

**The file could not be saved.** It is probably open in Excel, which locks it. In the terminal, the program saves under another name and tells you which one.

## Update, uninstall

From the folder of the project:

```powershell
git pull
```

```powershell
python -m pip install .
```

To uninstall:

```powershell
python -m pip uninstall list-scraper
```
