FROM python:3-alpine

RUN pip3 install --no-cache-dir docker
RUN mkdir /hoster
WORKDIR /hoster
ADD hoster.py /hoster/

CMD ["python3", "-u", "hoster.py"]



