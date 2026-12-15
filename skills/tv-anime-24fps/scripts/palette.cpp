// One RGB24 frame on stdin. Palette swatches: three 8-bit channels per line.
#include <algorithm>
#include <array>
#include <cmath>
#include <charconv>
#include <string_view>
#include <iostream>
#include <fstream>
#include <vector>
using namespace std;
using RGB=array<unsigned char,3>;
using Color=array<int,3>;
template<class T,class U> int distanceRGB(const T &a,const U &b){
    return max({abs(a[0]-b[0]),abs(a[1]-b[1]),abs(a[2]-b[2])});
}
// Guard the transfer against a colour match on a distant antialiased line.
// Require one 2x2 block consistent with this swatch in the 5x5 neighbourhood.
bool supported(const vector<RGB>& src,int w,int h,int x,int y,const Color& p){
    for(int v=max(y-2,0);v<=min(y+1,h-2);++v){
        for(int u=max(x-2,0);u<=min(x+1,w-2);++u){
            int i=v*w+u;
            if(distanceRGB(src[i],p)<12 && distanceRGB(src[i+1],p)<12 &&
               distanceRGB(src[i+w],p)<12 && distanceRGB(src[i+w+1],p)<12)return true;
        }
    }
    return false;
}
// Two tones of the same pigment in a manually isolated crop, e.g. one iris.
// Measure proximity in RGB space, preserving local variation between swatches.
// Do not mix spatial neighbours, change geometry or spill into the protected ink.
RGB tones(const RGB& rgb,const vector<Color>& from,const vector<Color>& to,int ink){
    int peak=*max_element(rgb.begin(),rgb.end());
    if(peak<=ink)return rgb;
    double dot=0, norm=0;
    for(int i=0;i<3;i++){
        double v=from[1][i]-from[0][i];
        dot+=(rgb[i]-from[0][i])*v;
        norm+=v*v;
    }
    double t=clamp(dot/norm,0.,1.), distance=0, low=255, high=-255;
    for(int i=0;i<3;i++){
        double sample=(1-t)*from[0][i]+t*from[1][i];
        double residual=rgb[i]-sample;
        distance=max(distance,abs(residual));
        low=min(low,residual);
        high=max(high,residual);
    }
    // Reject near-neutral skin / eye white even if its brightness matches.
    double chroma=clamp((24-(high-low))/12,0.,1.);
    double weight=chroma*clamp((32-distance)/16,0.,1.)*min(1.,(peak-ink-1)/20.);
    RGB out=rgb;
    for(int i=0;i<3;i++){
        double shift=(1-t)*(to[0][i]-from[0][i])+t*(to[1][i]-from[1][i]);
        out[i]=clamp(lround(rgb[i]+weight*shift),0L,255L);
    }
    return out;
}
int main(int argc,char**argv){
    if(argc!=4&&argc!=5&&argc!=7)return 2;
    bool transfer=argc>=5, paired=false;
    int ink=-1;
    if(argc==7){
        paired=string_view(argv[5])=="--tones";
        if(!paired && string_view(argv[5])!="--ink-limit")return 2;
        string_view value=argv[6];
        auto end=value.data()+value.size();
        auto parsed=from_chars(value.data(),end,ink);
        if(parsed.ec!=errc{}||parsed.ptr!=end||ink<0||ink>=255)return 2;
    }
    int w=atoi(argv[1]),h=atoi(argv[2]);
    if(w<3||h<3||w>8192||h>8192)return 2;
    ifstream file(argv[3]);
    vector<Color> colors;
    Color c;
    while(file>>ws && !file.eof()){
        if(!(file>>c[0]>>c[1]>>c[2]))return 3;
        for(int v:c)if(v<0||v>255)return 3;
        for(auto s:colors)if(distanceRGB(c,s)<24)return 3;
        colors.push_back(c);
    }
    if(colors.empty() || (paired && colors.size()!=2))return 3;
    vector<Color> targets=colors;
    if(transfer){
        ifstream dest(argv[4]);
        for(auto &p:targets)for(int &v:p)if(!(dest>>v)||v<0||v>255)return 3;
        dest>>ws; if(!dest.eof())return 3;
    }
    if(transfer){
        for(size_t i=0;i<colors.size();i++){
            if(distanceRGB(colors[i],targets[i])>20 ||
               *max_element(colors[i].begin(),colors[i].end())<=ink ||
               *max_element(targets[i].begin(),targets[i].end())<=ink)return 3;
            for(size_t j=0;j<i;j++)if(distanceRGB(colors[i],colors[j])<80)return 3;
        }
    }
    vector<RGB> src(w*h);
    if(!cin.read((char*)src.data(),w*h*3)||cin.peek()!=EOF)return 4;
    auto out=src;
    if(paired){
        for(int i=0;i<w*h;i++){
            out[i]=tones(src[i],colors,targets,ink);
            if(out[i]!=src[i] && (i<w || i>=w*(h-1) || i%w==0 || i%w==w-1))return 5;
        }
        return cout.write((char*)out.data(),w*h*3)?0:5;
    }
    for(int y=1;y<h-1;y++)for(int x=1;x<w-1;x++){
        int i=y*w+x;
        if(*max_element(src[i].begin(),src[i].end())<=ink)continue;
        for(size_t t=0;t<colors.size();t++){
            const auto &p=colors[t];
            int d=distanceRGB(src[i],p);
            if(d>=(transfer?40:12))continue;
            if(ink>=0 && !supported(src,w,h,x,y,p))continue;
            int edge=0;
            for(int j=-1;j<=1;j++)for(int k=-1;k<=1;k++)
                edge=max(edge,distanceRGB(src[i],src[i+j*w+k]));
            double strength=clamp((12-d)/6.,0.,1.)*clamp((16-edge)/10.,0.,1.);
            double shift=clamp((40-d)/20.,0.,1.);
            for(int k=0;k<3;k++){
                double v=src[i][k]+strength*(p[k]-src[i][k])+shift*(targets[t][k]-p[k]);
                out[i][k]=clamp(lround(v),0L,255L);
            }
        }
    }
    return cout.write((char*)out.data(),w*h*3)?0:5;
}
