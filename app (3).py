import streamlit as st
import requests
import csv
from io import StringIO
import time
import re
from urllib.parse import urlparse
import os

st.set_page_config(page_title="Google Maps Business Search", layout="wide", initial_sidebar_state="expanded")

def parse_address_components(full_address):
    """Parse full address into street, city, state, zip components"""
    if not full_address:
        return "", "", "", ""
    
    # Try to extract zip code first (5 digits, optionally followed by -4 digits)
    zip_match = re.search(r'\b(\d{5}(?:-\d{4})?)\b', full_address)
    zip_code = zip_match.group(1) if zip_match else ""
    
    # Remove zip code from address for further parsing
    address_without_zip = re.sub(r'\b\d{5}(?:-\d{4})?\b', '', full_address).strip()
    address_without_zip = re.sub(r',\s*$', '', address_without_zip)  # Remove trailing comma
    
    # Split by commas and clean up
    parts = [part.strip() for part in address_without_zip.split(',') if part.strip()]
    
    if len(parts) >= 3:
        # Format: "Street Address, City, State" 
        street_address = parts[0]
        city = parts[1]
        state = parts[2].strip()
        # Handle case where state might have extra text
        state_match = re.search(r'\b([A-Z]{2})\b', state)
        if state_match:
            state = state_match.group(1)
    elif len(parts) == 2:
        # Format: "Street Address, City State" 
        street_address = parts[0]
        city_state_part = parts[1]
        
        # Try to extract 2-letter state code from the end
        state_match = re.search(r'\b([A-Z]{2})\b', city_state_part)
        if state_match:
            state = state_match.group(1)
            # Remove state from city_state_part to get city
            city = re.sub(r'\b[A-Z]{2}\b', '', city_state_part).strip()
            city = re.sub(r',\s*$', '', city)  # Remove trailing comma
        else:
            # No state found, treat entire second part as city
            city = city_state_part
            state = ""
    elif len(parts) == 1:
        # Single part - likely just street address
        street_address = parts[0]
        city = ""
        state = ""
    else:
        # Fallback
        street_address = full_address
        city = ""
        state = ""
    
    return street_address.strip(), city.strip(), state.strip(), zip_code.strip()

def extract_base_company_name(full_name):
    """Extract base company name, removing location suffixes"""
    if not full_name:
        return ""
    
    # Remove common location patterns
    patterns_to_remove = [
        r'\s*-\s*[A-Za-z\s]+$',  # " - Location"
        r'\s*\([^)]*\)$',        # " (Location)"
        r'\s*#\d+$',             # " #123"
        r'\s*Suite\s+\w+$',      # " Suite A"
        r'\s*Ste\s+\w+$',        # " Ste A"
    ]
    
    base_name = full_name
    for pattern in patterns_to_remove:
        base_name = re.sub(pattern, '', base_name, flags=re.IGNORECASE)
    
    return base_name.strip()

def clean_phone_number(phone):
    """Clean phone number for comparison"""
    if not phone:
        return ""
    # Remove all non-digits
    return re.sub(r'\D', '', phone)

def get_root_url(url):
    """Extract root URL from full URL - returns only the root domain"""
    try:
        parsed = urlparse(url)
        domain = parsed.netloc.lower()
        
        # Remove mobile prefixes
        if domain.startswith('m.'):
            domain = domain[2:]
        
        # Remove www prefix
        if domain.startswith('www.'):
            domain = domain[4:]
        
        # Extract main domain only (remove subdomains)
        parts = domain.split('.')
        if len(parts) >= 2:
            # Keep only the last two parts (domain.com)
            domain = '.'.join(parts[-2:])
        
        return f"{parsed.scheme}://{domain}"
    except:
        return url

def is_excluded_domain(url, excluded_domains):
    """Check if URL domain is in the exclusion list"""
    if not url or not excluded_domains:
        return False
    
    try:
        domain = urlparse(url).netloc.lower()
        
        # Remove mobile and www prefixes
        if domain.startswith('m.'):
            domain = domain[2:]
        if domain.startswith('www.'):
            domain = domain[4:]
        
        # Extract main domain only
        parts = domain.split('.')
        if len(parts) >= 2:
            main_domain = '.'.join(parts[-2:])
        else:
            main_domain = domain
        
        for excluded in excluded_domains:
            excluded_lower = excluded.lower()
            # Check both full domain and main domain
            if excluded_lower in domain or excluded_lower in main_domain:
                return True
            # Also check if domain contains excluded term (for cases like "target" in domain)
            if excluded_lower.replace('.com', '').replace('.net', '').replace('.org', '') in main_domain:
                return True
        return False
    except:
        return False



def is_excluded_business(business_name, excluded_list):
    """Check if business is on the exclusion list"""
    if not business_name or not excluded_list:
        return False
    
    business_lower = business_name.lower()
    for excluded in excluded_list:
        if excluded.lower() in business_lower:
            return True
    return False

def search_google_maps(search_term, num_results, api_key, required_city=None):
    """Search Google Maps and extract business information"""
    try:
        businesses = []
        processed_names = set()
        processed_phones = set()
        processed_domains = set()
        
        # Excluded business names
        excluded_names = [
            'walmart', 'target', 'costco', 'sam\'s club', 'samsclub',
            'lenscrafters', 'pearle vision', 'america\'s best', 'warby parker',
            'visionworks', 'clarkson eyecare', 'stanton optical', 'erkers', 'mercy',
            'myeyedr'
        ]
        
        # Excluded URL domains
        excluded_domains = [
            'lenscrafters.com', 'pearlevision.com', 'target.com', 'clarksoneyecare.com',
            'erkers.com', 'walmart.com', 'mercy.net', 'healthgrades.com', 'ssmhealth.com',
            'bjc.org', 'medicare-providers.net', 'hub.biz', 'city-data.com', '.edu',
            'myeyedr.com', 'visionworks.com', 'nationalvision.com', 'lasikplus.com',
            'birdeye.com', 'eyeglassworld.com', 'carecredit.com', 'sharecare.com',
            'instagram.com', 'youtube.com', 'chamberofcommerce', 'eyemartexpress.com',
            'lasikvisioninstitute.com'
        ]
        
        st.write(f"Searching Google Maps for {num_results} results...")
        
        url = "https://serpapi.com/search"
        
        # Start with reasonable amount - SERP API has limits
        initial_fetch = min(20, num_results)
        
        # Get initial results
        params = {
            "engine": "google_maps",
            "q": search_term,
            "api_key": api_key,
            "num": initial_fetch,
            "hl": "en",
            "gl": "us"
        }
        
        response = requests.get(url, params=params, timeout=30)
        
        if response.status_code != 200:
            st.error(f"SERP API error: {response.status_code}")
            st.error(f"Response: {response.text}")
            return []
        
        data = response.json()
        local_results = data.get('local_results', [])
        
        # Get coordinates for pagination - try multiple sources
        ll_coords = None
        search_metadata = data.get('search_metadata', {})
        
        # Try to get coordinates from various metadata sources
        if 'google_maps_url' in search_metadata:
            url_str = search_metadata['google_maps_url']
            coord_match = re.search(r'@([-\d\.]+),([-\d\.]+)', url_str)
            if coord_match:
                lat = round(float(coord_match.group(1)), 6)
                lng = round(float(coord_match.group(2)), 6)
                ll_coords = f"{lat},{lng}"
                st.write(f"Found coordinates from URL: {ll_coords}")
        
        # Try to extract from search parameters or other metadata
        if not ll_coords:
            search_params = data.get('search_parameters', {})
            if 'll' in search_params:
                ll_coords = search_params['ll']
                st.write(f"Found coordinates from parameters: {ll_coords}")
        
        # If still no coordinates, try extracting from the first result's location
        if not ll_coords and local_results:
            for result in local_results:
                if 'gps_coordinates' in result:
                    gps = result['gps_coordinates']
                    ll_coords = f"{gps['latitude']},{gps['longitude']}"
                    st.write(f"Found coordinates from first result: {ll_coords}")
                    break
        
        st.write(f"Processing {len(local_results)} initial results from page 1...")
        st.write(f"Total raw results fetched: {len(local_results)}")
        
        # Debug: Show how many get filtered at each step
        total_processed = 0
        filtered_closed = 0
        filtered_excluded_names = 0
        filtered_no_phone = 0
        filtered_duplicates = 0
        filtered_domains = 0
        
        # Process initial results
        for result in local_results:
            if len(businesses) >= num_results:
                break
                
            try:
                total_processed += 1
                name = result.get('title', '').strip()
                address = result.get('address', '').strip()
                phone = result.get('phone', '').strip()
                website = result.get('website', '').strip()
                rating = result.get('rating', '')
                reviews = result.get('reviews', '')
                # Get operating hours - full weekly schedule
                operating_hours = result.get('operating_hours', {})
                if operating_hours:
                    # Format the operating hours into a readable string
                    hours_list = []
                    day_order = ['monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday']
                    for day in day_order:
                        if day in operating_hours:
                            day_hours = operating_hours[day]
                            if day_hours and day_hours.lower() != 'closed':
                                # Clean up Unicode characters and normalize text
                                clean_hours = day_hours.replace('\u202f', ' ').replace('–', '-').replace('—', '-')
                                hours_list.append(f"{day.title()}: {clean_hours}")
                            else:
                                hours_list.append(f"{day.title()}: Closed")
                    hours = "; ".join(hours_list) if hours_list else result.get('hours', '') or result.get('open_state', '')
                else:
                    hours = result.get('hours', '') or result.get('open_state', '')
                
                # Construct Google Maps business listing URL using place_id
                place_id = result.get('place_id', '')
                gps_coords = result.get('gps_coordinates', {})
                
                if place_id:
                    # Use place_id to create direct Google Maps business URL
                    google_maps_url = f"https://www.google.com/maps/place/?q=place_id:{place_id}"
                elif gps_coords and 'latitude' in gps_coords and 'longitude' in gps_coords:
                    # Fallback to coordinates search if no place_id
                    lat = gps_coords['latitude']
                    lng = gps_coords['longitude']
                    business_name_encoded = name.replace(' ', '+').replace(',', '').replace('&', 'and')
                    google_maps_url = f"https://www.google.com/maps/search/{business_name_encoded}/@{lat},{lng},15z"
                else:
                    google_maps_url = ""
                

                
                if not name:
                    continue
                
                # Check if permanently closed or temporarily closed
                result_str = str(result).lower()
                if 'permanently closed' in result_str or 'temporarily closed' in result_str:
                    filtered_closed += 1
                    continue
                
                # Check for excluded business names
                if any(excluded_name.lower() in name.lower() for excluded_name in excluded_names):
                    filtered_excluded_names += 1
                    st.write(f"Skipping {name} - excluded business")
                    continue
                
                # Check for duplicate company names
                base_name = extract_base_company_name(name)
                if base_name in processed_names:
                    filtered_duplicates += 1
                    continue
                
                # Skip if no phone number (but be more lenient)
                if not phone:
                    filtered_no_phone += 1
                    continue
                
                # Check for duplicate phone numbers
                clean_phone = clean_phone_number(phone)
                if clean_phone in processed_phones:
                    filtered_duplicates += 1
                    continue
                
                # Skip if no website
                if not website:
                    continue
                
                # Convert to root URL and check domains only if website exists
                if website:
                    website = get_root_url(website)
                    
                    # Check for excluded domains
                    if is_excluded_domain(website, excluded_domains):
                        filtered_domains += 1
                        st.write(f"Skipping {name} - excluded domain: {website}")
                        continue
                
                # Check for duplicate domains only if website exists
                if website:
                    try:
                        domain = urlparse(website).netloc.lower()
                        if domain.startswith('m.'):
                            domain = domain[2:]
                        if domain.startswith('www.'):
                            domain = domain[4:]
                        
                        # Extract main domain
                        parts = domain.split('.')
                        if len(parts) >= 2:
                            main_domain = '.'.join(parts[-2:])
                        else:
                            main_domain = domain
                        
                        if main_domain in processed_domains:
                            filtered_duplicates += 1
                            continue
                        processed_domains.add(main_domain)
                    except:
                        pass  # Don't skip if domain parsing fails
                
                # Parse address
                street_address, city, state, zip_code = parse_address_components(address)
                
                # Check if city matches required city filter
                if required_city and city.lower() != required_city.lower():
                    continue
                
                business = {
                    'name': name,
                    'street_address': street_address,
                    'city': city,
                    'state': state,
                    'zip_code': zip_code,
                    'phone': phone,
                    'website': website,
                    'google_maps_url': google_maps_url,
                    'rating': rating,
                    'reviews': reviews,
                    'hours': hours
                }
                
                businesses.append(business)
                processed_names.add(base_name)
                processed_phones.add(clean_phone)
                
                st.write(f"✅ Added: {name} ({len(businesses)}/{num_results})")
                
            except Exception as e:
                st.write(f"Error processing result: {str(e)}")
                continue
        
        # Show filtering statistics
        st.write(f"📊 Filtering Statistics (Page 1):")
        st.write(f"- Total processed: {total_processed}")
        st.write(f"- Filtered - Closed: {filtered_closed}")
        st.write(f"- Filtered - Excluded names: {filtered_excluded_names}")
        st.write(f"- Filtered - No phone: {filtered_no_phone}")
        st.write(f"- Filtered - Duplicates: {filtered_duplicates}")
        st.write(f"- Filtered - Excluded domains: {filtered_domains}")
        st.write(f"- ✅ Valid businesses found: {len(businesses)}")
        
        # Try to get more results if needed (multi-page search)
        if len(businesses) < num_results and ll_coords:
            for page_num in range(2, 11):  # Pages 2-10
                if len(businesses) >= num_results:
                    break
                    
                start_pos = (page_num - 1) * 20
                st.write(f"Need {num_results - len(businesses)} more results, trying page {page_num}...")
                
                params_page = {
                    "engine": "google_maps",
                    "q": search_term,
                    "api_key": api_key,
                    "start": start_pos,
                    "ll": f"@{ll_coords},15z",
                    "hl": "en",
                    "gl": "us"
                }
                
                try:
                    response = requests.get(url, params=params_page, timeout=30)
                    if response.status_code == 200:
                        data = response.json()
                        page_results = data.get('local_results', [])
                        st.write(f"Page {page_num} returned {len(page_results)} results")
                        
                        if not page_results:
                            st.write(f"No more results available on page {page_num}")
                            break
                        
                        page_added = 0
                        for result in page_results:
                            if len(businesses) >= num_results:
                                break
                                
                            try:
                                name = result.get('title', '').strip()
                                address = result.get('address', '').strip()
                                phone = result.get('phone', '').strip()
                                website = result.get('website', '').strip()
                                rating = result.get('rating', '')
                                reviews = result.get('reviews', '')
                                # Get operating hours - full weekly schedule
                                operating_hours = result.get('operating_hours', {})
                                if operating_hours:
                                    # Format the operating hours into a readable string
                                    hours_list = []
                                    day_order = ['monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday']
                                    for day in day_order:
                                        if day in operating_hours:
                                            day_hours = operating_hours[day]
                                            if day_hours and day_hours.lower() != 'closed':
                                                # Clean up Unicode characters and normalize text
                                                clean_hours = day_hours.replace('\u202f', ' ').replace('–', '-').replace('—', '-')
                                                hours_list.append(f"{day.title()}: {clean_hours}")
                                            else:
                                                hours_list.append(f"{day.title()}: Closed")
                                    hours = "; ".join(hours_list) if hours_list else result.get('hours', '') or result.get('open_state', '')
                                else:
                                    hours = result.get('hours', '') or result.get('open_state', '')
                                # Construct Google Maps business listing URL using place_id
                                place_id = result.get('place_id', '')
                                gps_coords = result.get('gps_coordinates', {})
                                
                                if place_id:
                                    # Use place_id to create direct Google Maps business URL
                                    google_maps_url = f"https://www.google.com/maps/place/?q=place_id:{place_id}"
                                elif gps_coords and 'latitude' in gps_coords and 'longitude' in gps_coords:
                                    # Fallback to coordinates search if no place_id
                                    lat = gps_coords['latitude']
                                    lng = gps_coords['longitude']
                                    business_name_encoded = name.replace(' ', '+').replace(',', '').replace('&', 'and')
                                    google_maps_url = f"https://www.google.com/maps/search/{business_name_encoded}/@{lat},{lng},15z"
                                else:
                                    google_maps_url = ""
                                

                                
                                if not name or not phone or not website:
                                    continue
                                
                                # Apply same filtering logic
                                result_str = str(result).lower()
                                if 'permanently closed' in result_str or 'temporarily closed' in result_str:
                                    continue
                                
                                if any(excluded_name.lower() in name.lower() for excluded_name in excluded_names):
                                    continue
                                
                                base_name = extract_base_company_name(name)
                                if base_name in processed_names:
                                    continue
                                
                                clean_phone = clean_phone_number(phone)
                                if clean_phone in processed_phones:
                                    continue
                                
                                if website:
                                    website = get_root_url(website)
                                    if is_excluded_domain(website, excluded_domains):
                                        continue
                                    
                                    try:
                                        domain = urlparse(website).netloc.lower()
                                        if domain.startswith('m.'):
                                            domain = domain[2:]
                                        if domain.startswith('www.'):
                                            domain = domain[4:]
                                        
                                        parts = domain.split('.')
                                        if len(parts) >= 2:
                                            main_domain = '.'.join(parts[-2:])
                                        else:
                                            main_domain = domain
                                        
                                        if main_domain in processed_domains:
                                            continue
                                        processed_domains.add(main_domain)
                                    except:
                                        pass
                                
                                street_address, city, state, zip_code = parse_address_components(address)
                                
                                # Check if city matches required city filter
                                if required_city and city.lower() != required_city.lower():
                                    continue
                                
                                business = {
                                    'name': name,
                                    'street_address': street_address,
                                    'city': city,
                                    'state': state,
                                    'zip_code': zip_code,
                                    'phone': phone,
                                    'website': website,
                                    'google_maps_url': google_maps_url,
                                    'rating': rating,
                                    'reviews': reviews,
                                    'hours': hours
                                }
                                
                                businesses.append(business)
                                processed_names.add(base_name)
                                processed_phones.add(clean_phone)
                                page_added += 1
                                
                                st.write(f"✅ Page {page_num} - Added: {name} ({len(businesses)}/{num_results})")
                                
                            except Exception as e:
                                continue
                        
                        st.write(f"Page {page_num} added {page_added} additional businesses")
                        
                        if page_added == 0:
                            st.write(f"No valid businesses found on page {page_num}, stopping search")
                            break
                            
                        time.sleep(1)  # Rate limiting between pages
                    else:
                        st.write(f"Page {page_num} search failed with status {response.status_code}")
                        break
                except Exception as e:
                    st.write(f"Error fetching page {page_num}: {str(e)}")
                    break
        
        # Final summary
        if len(businesses) >= num_results:
            st.success(f"Successfully found {len(businesses)} businesses (requested: {num_results})")
        else:
            st.warning(f"Found {len(businesses)} businesses out of {num_results} requested. This may be due to filtering or limited availability in the search area.")
        
        return businesses
        
    except Exception as e:
        st.error(f"Error in search_google_maps: {str(e)}")
        return []

def convert_to_csv(businesses):
    """Convert business list to CSV format"""
    if not businesses:
        return ""
    
    output = StringIO()
    fieldnames = ['name', 'street_address', 'city', 'state', 'zip_code', 'phone', 'website', 'google_maps_url', 'rating', 'reviews', 'hours']
    writer = csv.DictWriter(output, fieldnames=fieldnames)
    
    writer.writeheader()
    for business in businesses:
        writer.writerow(business)
    
    return output.getvalue()

def main():
    """Main Streamlit application"""
    st.title("🔍 Google Maps Business Search")
    st.markdown("Search for businesses on Google Maps and export results to CSV")
    
    # Sidebar for configuration
    with st.sidebar:
        st.header("Configuration")
        
        st.markdown("### How to use:")
        st.markdown("""
        1. Enter your SERP API key below
        2. Enter a search term (e.g., "optometrists in New York")
        3. Set the number of results you want
        4. Optionally filter by specific city
        5. Click 'Search Businesses'
        6. Download results as CSV
        """)
    
    # Main content area - API key and search inputs
    st.markdown("### Search Configuration")
    
    # API Key input (moved to main area)
    api_key = st.text_input(
        "SERP API Key", 
        type="password",
        value=os.getenv("SERP_API_KEY", ""),
        help="Enter your SERP API key from serpapi.com",
        placeholder="Enter your SERP API key here..."
    )
    
    if not api_key:
        st.warning("⚠️ Please enter your SERP API key to begin searching")
    
    # Search term (full width)
    search_term = st.text_input(
        "Search Term",
        placeholder="e.g., optometrists in New York, NY",
        help="Enter your search query as you would type it in Google Maps"
    )
    
    col1, col2 = st.columns([1, 1])
    
    with col1:
        num_results = st.number_input(
            "Number of Results",
            min_value=1,
            max_value=100,
            value=20,
            help="How many businesses to find (max 100)"
        )
    
    with col2:
        required_city = st.text_input(
            "Required City",
            placeholder="e.g., Arlington",
            help="Filter results to only include businesses in this city (optional)"
        )
    
    # Search button
    search_button = st.button("🔍 Search Businesses", type="primary", disabled=not api_key or not search_term)
    
    # Initialize session state
    if 'businesses' not in st.session_state:
        st.session_state.businesses = []
    
    # Handle search
    if search_button and api_key and search_term:
        with st.spinner("Searching Google Maps..."):
            businesses = search_google_maps(search_term, num_results, api_key, required_city)
            st.session_state.businesses = businesses
    
    # Display results
    if st.session_state.businesses:
        st.markdown("---")
        st.subheader(f"📊 Search Results ({len(st.session_state.businesses)} businesses)")
        
        # Display results in a table
        if st.session_state.businesses:
            # Create a more readable display format
            display_data = []
            for business in st.session_state.businesses:
                full_address = f"{business['street_address']}, {business['city']}, {business['state']} {business['zip_code']}".strip(', ')
                display_data.append({
                    'Business Name': business['name'],
                    'Address': full_address,
                    'Phone': business['phone'],
                    'Website': business['website'],
                    'Google Maps URL': business['google_maps_url'] if business['google_maps_url'] else 'Not available',
                    'Rating': business['rating'] if business['rating'] else 'Not available',
                    'Reviews': business['reviews'] if business['reviews'] else 'Not available',
                    'Hours': business['hours'] if business['hours'] else 'Not available'
                })
            
            st.dataframe(display_data, use_container_width=True)
        
        # CSV Export
        st.markdown("---")
        col1, col2 = st.columns([1, 1])
        
        with col1:
            csv_data = convert_to_csv(st.session_state.businesses)
            if csv_data:
                st.download_button(
                    label="📥 Download CSV",
                    data=csv_data,
                    file_name=f"google_maps_businesses_{int(time.time())}.csv",
                    mime="text/csv",
                    type="primary"
                )
        
        with col2:
            if st.button("🗑️ Clear Results"):
                st.session_state.businesses = []
                st.rerun()
    
    # Footer
    st.markdown("---")
    st.markdown("""
    <div style='text-align: center; color: #666;'>
        <small>
        This application uses the SERP API to search Google Maps for business information.<br>
        Results are filtered to remove duplicates and excluded business types.
        </small>
    </div>
    """, unsafe_allow_html=True)

if __name__ == "__main__":
    main()
