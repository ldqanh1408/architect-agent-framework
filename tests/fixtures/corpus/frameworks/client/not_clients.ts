import { HttpClient } from './unrelated';
function fetch(url: string) { return url; }
fetch('/local');
axios.get('/unbound');
cache.get('/ordinary');
class Values {
    constructor(private http: HttpClient) {}
    run() { this.http.get('/ordinary'); }
}
$.ajax('/unbound');
$http.get('/unbound');
http.get('/unbound');
