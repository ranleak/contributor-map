import sys
import os
import math
import random
import io
import requests
from typing import List, Dict, Any, Tuple, Optional
from PIL import Image, ImageDraw, ImageOps

# Import rich elements for a beautiful CLI experience
try:
    from rich.console import Console
    from rich.prompt import Prompt, Confirm
    from rich.progress import Progress, SpinnerColumn, TextColumn, BarColumn, TaskProgressColumn
    from rich.table import Table
    from rich.panel import Panel
    from rich.status import Status
except ImportError:
    print("Error: The 'rich' library is required to run this script.")
    print("Please install it using: pip install rich requests pillow")
    sys.exit(1)

# Initialize Rich Console
console = Console()

class Contributor:
    def __init__(self, login: str, avatar_url: str, contributions: int):
        self.login = login
        self.avatar_url = avatar_url
        self.contributions = contributions
        self.image: Optional[Image.Image] = None
        self.radius: float = 0.0
        self.x: float = 0.0
        self.y: float = 0.0

def parse_github_url(url_or_repo: str) -> Optional[Tuple[str, str]]:
    """
    Parses a input string which could be:
    - 'owner/repo'
    - 'https://github.com/owner/repo'
    - 'https://github.com/owner/repo.git'
    Returns (owner, repo) or None if invalid.
    """
    cleaned = url_or_repo.strip()
    if "github.com/" in cleaned:
        parts = cleaned.split("github.com/")[-1].split("/")
        if len(parts) >= 2:
            owner = parts[0]
            repo = parts[1].replace(".git", "").split("?")[0]
            return owner, repo
    else:
        parts = cleaned.split("/")
        if len(parts) == 2:
            return parts[0], parts[1]
    return None

def fetch_contributors(owner: str, repo: str, token: Optional[str] = None) -> List[Contributor]:
    """
    Fetches the full list of contributors for a given repository.
    Handles pagination automatically.
    """
    contributors = []
    headers = {"Accept": "application/vnd.github+json"}
    if token:
        headers["Authorization"] = f"token {token}"
        
    url = f"https://api.github.com/repos/{owner}/{repo}/contributors"
    params = {"per_page": 100, "page": 1}
    
    with Status(f"[bold yellow]Querying GitHub API for [cyan]{owner}/{repo}[/cyan]...", console=console) as status:
        while url:
            response = requests.get(url, headers=headers, params=params)
            
            # Check rate limits or errors
            if response.status_code == 403:
                rate_limit_remaining = response.headers.get("X-RateLimit-Remaining")
                if rate_limit_remaining == "0":
                    console.print("[bold red]Error: GitHub API Rate Limit Exceeded![/bold red]")
                    console.print("Consider providing a GitHub Personal Access Token to increase limits.")
                else:
                    console.print(f"[bold red]Error 403: Access Forbidden ({response.json().get('message', '')})[/bold red]")
                break
            elif response.status_code != 200:
                console.print(f"[bold red]Error {response.status_code}: {response.json().get('message', 'Unknown Error')}[/bold red]")
                break
                
            data = response.json()
            if not data:
                break
                
            for item in data:
                # Filter out anonymous or bot accounts if desired, or keep them
                contributors.append(Contributor(
                    login=item["login"],
                    avatar_url=item["avatar_url"],
                    contributions=item["contributions"]
                ))
                
            # Handle Pagination via Link Header
            if "link" in response.headers:
                links = response.headers["link"].split(",")
                next_url = None
                for link in links:
                    if 'rel="next"' in link:
                        next_url = link.split(";")[0].strip("<> ")
                        break
                if next_url:
                    # Clean parameter parsing since URL is already complete
                    url = next_url
                    params = {} # Clear params since they're in the next_url
                else:
                    url = None
            else:
                url = None
                
    return contributors

def download_avatars(contributors: List[Contributor]) -> List[Contributor]:
    """
    Downloads avatar images in parallel/sequence with a beautiful rich Progress Bar.
    """
    successful_contributors = []
    
    console.print(f"\n[bold green]Downloading {len(contributors)} contributor avatars...[/bold green]")
    
    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        BarColumn(),
        TaskProgressColumn(),
        console=console
    ) as progress:
        task = progress.add_task("[cyan]Downloading avatars...", total=len(contributors))
        
        for c in contributors:
            progress.update(task, description=f"[cyan]Downloading [yellow]@{c.login}[/yellow]")
            try:
                # 10s timeout to avoid getting stuck
                res = requests.get(c.avatar_url, timeout=10)
                if res.status_code == 200:
                    c.image = Image.open(io.BytesIO(res.content)).convert("RGBA")
                    successful_contributors.append(c)
                else:
                    progress.console.print(f"[red]Failed to download avatar for @{c.login} (Status {res.status_code})[/red]")
            except Exception as e:
                progress.console.print(f"[red]Error downloading @{c.login}: {str(e)}[/red]")
            
            progress.advance(task)
            
    return successful_contributors

def make_circular_avatar(img: Image.Image, size: int) -> Image.Image:
    """
    Crops an image into a perfect high-quality circle with anti-aliasing.
    """
    # Resize image to target size * 2 for supersampling (high quality anti-aliasing)
    oversize = size * 2
    img_resized = img.resize((oversize, oversize), Image.Resampling.LANCZOS)
    
    # Create high-res alpha mask
    mask = Image.new("L", (oversize, oversize), 0)
    draw = ImageDraw.Draw(mask)
    draw.ellipse((0, 0, oversize, oversize), fill=255)
    
    # Apply mask
    output = Image.new("RGBA", (oversize, oversize), (0, 0, 0, 0))
    output.paste(img_resized, (0, 0), mask=mask)
    
    # Downscale back to target size
    final_img = output.resize((size, size), Image.Resampling.LANCZOS)
    return final_img

def assign_radii(contributors: List[Contributor], min_r: float, max_r: float):
    """
    Assigns scaled radii to each contributor based on log of contributions.
    """
    if not contributors:
        return
    max_commits = contributors[0].contributions
    min_commits = contributors[-1].contributions
    
    for c in contributors:
        if max_commits == min_commits:
            factor = 0.5
        else:
            # Logarithmic scaling balances large differences in contribution scales
            factor = math.log(c.contributions + 1) / math.log(max_commits + 1)
            
        c.radius = min_r + factor * (max_r - min_r)

def compute_positions_spiral(contributors: List[Contributor], min_r: float, max_r: float, padding: float) -> Tuple[float, float, float, float]:
    """
    Arranges contributors in a tight spiral starting from the center.
    The highest contributors are placed in the center with larger radii,
    and lesser contributors spiral outwards with smaller radii.
    """
    if not contributors:
        return 0, 0, 0, 0

    # Ensure contributors are sorted by contributions descending
    contributors = sorted(contributors, key=lambda x: x.contributions, reverse=True)
    assign_radii(contributors, min_r, max_r)

    # Position the first element at (0, 0)
    contributors[0].x = 0.0
    contributors[0].y = 0.0
    
    placed_circles = [contributors[0]]
    golden_angle = 137.5 * (math.pi / 180.0)
    
    for index in range(1, len(contributors)):
        c = contributors[index]
        theta = index * golden_angle
        step = 2.0
        placed = False
        r_spiral = min_r
        
        while not placed:
            cx = r_spiral * math.cos(theta)
            cy = r_spiral * math.sin(theta)
            
            collision = False
            for p in placed_circles:
                dx = cx - p.x
                dy = cy - p.y
                dist = math.sqrt(dx*dx + dy*dy)
                min_dist = c.radius + p.radius + padding
                if dist < min_dist:
                    collision = True
                    break
                    
            if not collision:
                c.x = cx
                c.y = cy
                placed_circles.append(c)
                placed = True
            else:
                r_spiral += step

    # Compute bounding boxes
    min_x = min(c.x - c.radius for c in contributors)
    max_x = max(c.x + c.radius for c in contributors)
    min_y = min(c.y - c.radius for c in contributors)
    max_y = max(c.y + c.radius for c in contributors)
    
    return min_x, max_x, min_y, max_y

def compute_positions_rectangular(contributors: List[Contributor], min_r: float, max_r: float, padding: float) -> Tuple[float, float, float, float]:
    """
    Arranges contributors in clean, centered rectangular rows (gallery-style),
    with top contributors near the top and centered.
    """
    if not contributors:
        return 0, 0, 0, 0

    # Ensure contributors are sorted by contributions descending
    contributors = sorted(contributors, key=lambda x: x.contributions, reverse=True)
    assign_radii(contributors, min_r, max_r)

    # Calculate optimal rectangular row width based on the number of elements
    num_contributors = len(contributors)
    avg_diameter = sum(c.radius * 2 for c in contributors) / num_contributors
    
    # We aim for roughly square or standard wide screen ratio rows (approx 1.2 to 1.5 aspect ratio width)
    row_count_target = max(2, int(math.ceil(math.sqrt(num_contributors) * 0.85)))
    columns_target = max(2, int(math.ceil(num_contributors / row_count_target)))
    max_row_width = columns_target * (avg_diameter + padding)

    rows = []
    current_row = []
    current_x = 0.0

    # Pack elements into lines horizontally
    for c in contributors:
        diameter = c.radius * 2
        # If adding another element pushes beyond target row width, wrap to new row
        if current_row and (current_x + diameter > max_row_width):
            rows.append(current_row)
            current_row = []
            current_x = 0.0
        
        current_row.append(c)
        current_x += diameter + padding

    if current_row:
        rows.append(current_row)

    # Calculate maximum row width to align and center everything beautifully
    overall_max_row_width = 0.0
    for row in rows:
        row_width = sum(c.radius * 2 for c in row) + padding * (len(row) - 1)
        overall_max_row_width = max(overall_max_row_width, row_width)

    # Position each element vertically and horizontally (centered)
    current_y = 0.0
    for row in rows:
        row_width = sum(c.radius * 2 for c in row) + padding * (len(row) - 1)
        row_height = max(c.radius * 2 for c in row)
        
        # Center this specific row on the grid
        start_x = (overall_max_row_width - row_width) / 2.0
        
        running_x = start_x
        for c in row:
            # Align centers vertically within the row height
            y_offset = (row_height - c.radius * 2) / 2.0
            c.x = running_x + c.radius
            c.y = current_y + y_offset + c.radius
            running_x += (c.radius * 2) + padding
            
        current_y += row_height + padding

    # Bounding boxes
    min_x = 0.0
    max_x = overall_max_row_width
    min_y = 0.0
    max_y = current_y - padding

    return min_x, max_x, min_y, max_y

def render_map(
    contributors: List[Contributor], 
    output_path: str, 
    transparent: bool, 
    layout_style: str,
    min_radius: int = 24, 
    max_radius: int = 120, 
    padding: int = 8,
    canvas_padding: int = 80
):
    """
    Calculates layouts, resizes images to perfect circles, and paints them onto the canvas.
    """
    if not contributors:
        console.print("[bold red]No contributors to render.[/bold red]")
        return

    with Status(f"[bold yellow]Calculating [cyan]{layout_style}[/cyan] layout...", console=console) as status:
        if layout_style == "circle":
            min_x, max_x, min_y, max_y = compute_positions_spiral(contributors, min_radius, max_radius, padding)
        else:
            min_x, max_x, min_y, max_y = compute_positions_rectangular(contributors, min_radius, max_radius, padding)
        
        # Determine size of layout
        width_content = max_x - min_x
        height_content = max_y - min_y
        
        # Calculate canvas width and height
        img_width = int(width_content + 2 * canvas_padding)
        img_height = int(height_content + 2 * canvas_padding)
        
        # Ensure sizes are positive and decent base size
        img_width = max(img_width, 800)
        img_height = max(img_height, 800)
        
        # Shift coords so top-left is mapped nicely
        x_offset = -min_x + canvas_padding
        y_offset = -min_y + canvas_padding

    # Create the background canvas
    if transparent:
        bg_color = (0, 0, 0, 0)
        canvas = Image.new("RGBA", (img_width, img_height), bg_color)
    else:
        bg_color = (255, 255, 255, 255)
        canvas = Image.new("RGBA", (img_width, img_height), bg_color)

    # Render with interactive progress bar
    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        BarColumn(),
        TaskProgressColumn(),
        console=console
    ) as progress:
        task = progress.add_task("[magenta]Composing final image...", total=len(contributors))
        
        # Render smallest elements first so that larger avatars overlap on top cleanly if touching
        for c in sorted(contributors, key=lambda x: x.radius):
            progress.update(task, description=f"[magenta]Processing & pasting [yellow]@{c.login}[/yellow]")
            
            diameter = int(c.radius * 2)
            if diameter < 4:
                diameter = 4
                
            circular_avatar = make_circular_avatar(c.image, diameter)
            
            paste_x = int(c.x + x_offset - c.radius)
            paste_y = int(c.y + y_offset - c.radius)
            
            canvas.paste(circular_avatar, (paste_x, paste_y), mask=circular_avatar)
            progress.advance(task)

    # Save output
    with Status("[bold green]Saving generated map...", console=console) as status:
        if transparent:
            canvas.save(output_path, "PNG", optimize=True)
        else:
            final_jpg = canvas.convert("RGB")
            final_jpg.save(output_path, "JPEG", quality=95)

    console.print(f"\n[bold green]✓ Contributor map successfully saved to: [cyan]{output_path}[/cyan][/bold green]\n")

def display_welcome():
    console.print(Panel.fit(
        "[bold magenta]🐙 GitHub Contributor Map Generator 🐙[/bold magenta]\n"
        "[dim]Create beautiful packed avatar maps of git repository contributors.[/dim]",
        border_style="magenta"
    ))

def main():
    display_welcome()
    
    # 1. Ask user for Git Repo
    repo_input = Prompt.ask(
        "[bold yellow]Enter GitHub repository[/bold yellow]\n"
        "[dim](Format: 'owner/repo' or full HTTP URL, e.g., 'facebook/react' or 'https://github.com/psf/requests')[/dim]"
    )
    
    parsed = parse_github_url(repo_input)
    while not parsed:
        console.print("[red]Invalid format. Please enter a valid owner/repo path or GitHub URL.[/red]")
        repo_input = Prompt.ask("[bold yellow]Enter GitHub repository[/bold yellow]")
        parsed = parse_github_url(repo_input)
        
    owner, repo = parsed
    
    # 2. Optional Token for API Limits
    token_needed = Confirm.ask(
        "[bold yellow]Do you want to provide a GitHub Personal Access Token?[/bold yellow]\n"
        "[dim](Recommended to avoid rate limits for large/popular repositories)[/dim]",
        default=False
    )
    
    token = None
    if token_needed:
        token = Prompt.ask("[bold yellow]Enter GitHub PAT[/bold yellow]", password=True)
        
    # 3. Fetch list of contributors
    contributors = fetch_contributors(owner, repo, token)
    
    if not contributors:
        console.print("[bold red]No contributors found or unable to access repository context. Exiting.[/bold red]")
        return
        
    console.print(f"[green]Successfully fetched [bold]{len(contributors)}[/bold] contributors![/green]")
    
    # Show top contributors preview table
    table = Table(title=f"Top Contributor Preview for {owner}/{repo}", header_style="bold cyan")
    table.add_column("Rank", justify="center")
    table.add_column("Username", style="yellow")
    table.add_column("Contributions", justify="right")
    
    for i, c in enumerate(contributors[:10], start=1):
        table.add_row(str(i), f"@{c.login}", f"{c.contributions:,}")
        
    console.print(table)
    
    if len(contributors) > 10:
        console.print(f"[dim]... and {len(contributors) - 10} more contributors.[/dim]\n")
        
    # Limit visualization if repo is huge
    if len(contributors) > 250:
        limit_input = Confirm.ask(
            f"[bold yellow]This repository has {len(contributors)} contributors. Would you like to limit the map to the top 200?[/bold yellow]\n"
            "[dim](Recommended for better performance and a cleaner visual output)[/dim]",
            default=True
        )
        if limit_input:
            contributors = contributors[:200]
            console.print(f"[cyan]Limited visualization pool to the top {len(contributors)} contributors.[/cyan]")

    # 4. Ask Layout Shape Choice
    layout_style = Prompt.ask(
        "[bold yellow]Choose Layout Shape[/bold yellow]",
        choices=["circle", "rectangle"],
        default="circle"
    )

    # 5. Ask Output Settings
    format_choice = Prompt.ask(
        "[bold yellow]Choose Output Format[/bold yellow]",
        choices=["png", "jpg"],
        default="png"
    )
    
    transparent = (format_choice == "png")
    
    if transparent:
        console.print("[cyan]Output format: Transparent Background PNG[/cyan]")
        default_filename = f"{owner}_{repo}_contributors.png"
    else:
        console.print("[cyan]Output format: White Background JPEG[/cyan]")
        default_filename = f"{owner}_{repo}_contributors.jpg"
        
    filename = Prompt.ask("[bold yellow]Enter output filename[/bold yellow]", default=default_filename)
    
    # Advanced customization options (optional prompts)
    customize = Confirm.ask("[bold yellow]Would you like to customize rendering size and spacing?[/bold yellow]", default=False)
    
    min_radius = 20
    max_radius = 120
    padding = 8
    
    if customize:
        min_radius = int(Prompt.ask("[bold yellow]Min avatar radius (px)[/bold yellow]", default="20"))
        max_radius = int(Prompt.ask("[bold yellow]Max avatar radius (px)[/bold yellow]", default="120"))
        padding = int(Prompt.ask("[bold yellow]Padding between avatars (px)[/bold yellow]", default="8"))

    # 6. Download Avatars
    successful_contributors = download_avatars(contributors)
    
    if not successful_contributors:
        console.print("[bold red]Failed to download any contributor avatars. Exiting.[/bold red]")
        return
        
    # 7. Render
    render_map(
        contributors=successful_contributors,
        output_path=filename,
        transparent=transparent,
        layout_style=layout_style,
        min_radius=min_radius,
        max_radius=max_radius,
        padding=padding
    )

if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        console.print("\n[red]Process aborted by user. Exiting gracefully.[/red]")
        sys.exit(0)